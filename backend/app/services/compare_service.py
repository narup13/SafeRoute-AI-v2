"""Route comparison orchestration service enforcing CARRE rules and explainability."""

from __future__ import annotations

from app.config import Settings
from app.data.loader import LoadedSnapshot
from app.risk.carre import (
    FACTOR_LABELS,
    EdgeMetrics,
    FactorEvidence,
    RouteEvaluation,
    evaluate_comparability,
    get_factor_weights,
    is_nighttime,
)
from app.risk.evidence_engine import (
    EvidenceEngineConfig,
    EvidenceObservation,
    EvidenceType,
    RouteEvidenceSummary,
    evaluate_edge_evidence,
    evaluate_route_evidence,
)
from app.services.weather_service import WeatherSnapshot
from app.routing.engine import (
    PathCandidate,
    build_geojson_coordinates,
    compute_candidate_routes,
    snap_to_nearest_node,
)
from app.schemas.contracts import (
    ComparisonSummary,
    Coordinate,
    FactorBreakdown,
    GeoJSONLineString,
    QualityComponentsSchema,
    ReasonItem,
    RouteCompareRequest,
    RouteCompareResponse,
    RouteEvidenceSummarySchema,
    RouteResult,
    SegmentSummary,
    SnapshotInfo,
)


class CompareError(Exception):
    def __init__(self, status_code: int, code: str, message: str, details: dict | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


def _check_pilot_bounds(coord: Coordinate, label: str, settings: Settings, snapshot: LoadedSnapshot) -> None:
    bounds = snapshot.bounds
    min_lat = float(bounds.get("min_lat", settings.pilot_min_lat))
    max_lat = float(bounds.get("max_lat", settings.pilot_max_lat))
    min_lon = float(bounds.get("min_lon", settings.pilot_min_lon))
    max_lon = float(bounds.get("max_lon", settings.pilot_max_lon))

    if not (min_lat <= coord.lat <= max_lat and min_lon <= coord.lon <= max_lon):
        raise CompareError(
            status_code=422,
            code="OUT_OF_PILOT_AREA",
            message=(
                f"{label} coordinates are outside the Chhatrapati Sambhajinagar pilot boundary "
                f"(lat {min_lat:.4f}–{max_lat:.4f}, lon {min_lon:.4f}–{max_lon:.4f})."
            ),
            details={"field": label.lower(), "bounds": bounds},
        )


def _build_factor_breakdown(ev: RouteEvaluation, mode: str = "drive") -> list[FactorBreakdown]:
    items: list[FactorBreakdown] = []
    weights = get_factor_weights(mode)
    for factor, weight in weights.items():
        miss = ev.factor_missing_fraction[factor]
        if miss >= 0.99:
            status = "unobserved"
        elif miss > 0.15:
            status = "partial"
        else:
            status = "observed"
        avg_h = ev.factor_hazard_avg[factor]
        items.append(
            FactorBreakdown(
                factor=factor,
                label=FACTOR_LABELS[factor],
                weight=weight,
                avg_hazard=None if avg_h is None else round(avg_h, 3),
                avg_quality=round(ev.factor_quality_avg[factor], 3),
                exposure_contribution=round(ev.factor_exposure[factor], 3),
                missing_fraction=round(miss, 3),
                status=status,  # type: ignore[arg-type]
            )
        )
    return items


def _find_hotspot(
    candidate: PathCandidate,
    snapshot: LoadedSnapshot,
) -> SegmentSummary | None:
    if not candidate.edge_metrics:
        return None
    # Highest risk-minute contribution segment
    worst: EdgeMetrics = max(candidate.edge_metrics, key=lambda m: m.risk * max(m.travel_min, 0.1))
    edge_meta = snapshot.edge_lookup.get(worst.edge_id, {})
    return SegmentSummary(
        edge_id=worst.edge_id,
        name=str(edge_meta.get("name", worst.edge_id)),
        length_m=round(float(edge_meta.get("length_m", 0.0)), 1),
        travel_min=round(worst.travel_min, 2),
        risk=round(worst.risk, 3),
        confidence=round(worst.confidence * 100.0, 1),
        observed_factors=[FACTOR_LABELS[f] for f in worst.observed_factors],
        missing_factors=[FACTOR_LABELS[f] for f in worst.missing_factors],
        is_hotspot=True,
    )


def _infer_evidence_type(ev: FactorEvidence) -> EvidenceType:
    if ev.is_synthetic:
        return "synthetic_fixture"
    src = (ev.source_id or "").lower()
    if "open-meteo" in src or "weather" in src:
        return "regional_weather"
    if "verified-community" in src or "audit" in src:
        return "moderator_verified_audit"
    if "official" in src or "morth" in src or "police" in src:
        return "official_verified"
    if "community" in src:
        return "community_unverified"
    return "osm_tag"


def _compute_route_evidence_summary(
    candidate: PathCandidate,
    snapshot: LoadedSnapshot,
    evidence_map: dict[str, dict[str, FactorEvidence]],
    *,
    mode: str = "drive",
    nighttime: bool = False,
) -> RouteEvidenceSummary:
    cfg = EvidenceEngineConfig(factor_weights=dict(get_factor_weights(mode)))
    edge_items = []
    for em in candidate.edge_metrics:
        fmap = evidence_map.get(em.edge_id, {})
        observations: list[EvidenceObservation] = []
        for factor, ev in fmap.items():
            # Strictly keep missing values unobserved — never fabricate 0.0 risk.
            if ev.value is None:
                continue
            val = max(0.0, min(1.0, float(ev.value)))
            observations.append(
                EvidenceObservation(
                    factor=factor,
                    value=val,
                    source_id=ev.source_id or f"unknown:{factor}",
                    evidence_type=_infer_evidence_type(ev),
                    observed_at=ev.observed_at,
                    expires_at=ev.expires_at,
                    is_synthetic=bool(ev.is_synthetic),
                    is_expired=bool(ev.is_expired),
                )
            )
        edge_assessment = evaluate_edge_evidence(
            em.edge_id,
            observations,
            config=cfg,
            nighttime=nighttime,
        )
        length_m = float(snapshot.edge_lookup.get(em.edge_id, {}).get("length_m", 0.0))
        edge_items.append((edge_assessment, em.travel_min, length_m))
    return evaluate_route_evidence(edge_items, config=cfg)


def _to_evidence_summary_schema(summary: RouteEvidenceSummary) -> RouteEvidenceSummarySchema:
    return RouteEvidenceSummarySchema(
        base_safety_score=summary.base_safety_score,
        evidence_confidence_score=summary.evidence_confidence_score,
        uncertainty_adjusted_score=summary.uncertainty_adjusted_score,
        evidence_status=summary.evidence_status,
        components=QualityComponentsSchema(
            coverage=summary.components.coverage,
            freshness=summary.components.freshness,
            source_reliability=summary.components.source_reliability,
            agreement=summary.components.agreement,
        ),
        unknown_distance_share=summary.unknown_distance_share,
        has_synthetic_data=summary.has_synthetic_data,
        conflict_count=summary.conflict_count,
        missing_factors=list(summary.missing_factors),
        stale_factors=list(summary.stale_factors),
        conflicting_factors=list(summary.conflicting_factors),
        source_ids=list(summary.source_ids),
        structured_explanations=list(summary.structured_explanations),
        disclaimer=summary.disclaimer,
    )


def _to_route_result(
    candidate: PathCandidate,
    snapshot: LoadedSnapshot,
    *,
    kind: str,
    label: str,
    fastest_min: float,
    eligible: bool,
    uncertain: bool,
    mode: str = "drive",
    evidence_summary: RouteEvidenceSummarySchema | None = None,
) -> RouteResult:
    coords = build_geojson_coordinates(snapshot.graph, candidate.edge_keys)
    overhead_min = candidate.evaluation.travel_min - fastest_min
    overhead_pct = (overhead_min / fastest_min * 100.0) if fastest_min > 0 else 0.0
    return RouteResult(
        route_id=f"{kind}-{'-'.join(e.edge_id for e in candidate.edge_metrics[:2])}-{len(candidate.edge_metrics)}",
        kind=kind,  # type: ignore[arg-type]
        label=label,
        geometry=GeoJSONLineString(coordinates=coords),
        travel_min=round(candidate.evaluation.travel_min, 2),
        distance_km=round(candidate.distance_km, 2),
        exposure_risk_min=round(candidate.evaluation.exposure_risk_min, 2),
        score=round(candidate.evaluation.score, 1),
        confidence=round(candidate.evaluation.confidence, 1),
        risk_estimate_uncertain=uncertain,
        eligible_within_cap=eligible,
        overhead_min=round(max(0.0, overhead_min), 2),
        overhead_pct=round(max(0.0, overhead_pct), 1),
        factor_breakdown=_build_factor_breakdown(candidate.evaluation, mode=mode),
        hotspot=_find_hotspot(candidate, snapshot),
        missing_factors=[FACTOR_LABELS[f] for f in candidate.evaluation.overall_missing_factors],
        edge_ids=[e.edge_id for e in candidate.edge_metrics],
        evidence_summary=evidence_summary,
    )


def _build_reasons(
    fastest: RouteEvaluation,
    alternative: RouteEvaluation | None,
    mode: str = "drive",
) -> list[ReasonItem]:
    reasons: list[ReasonItem] = []
    weights = get_factor_weights(mode)
    if alternative is None:
        for factor in weights:
            miss = fastest.factor_missing_fraction[factor]
            label = FACTOR_LABELS[factor]
            if miss > 0.25:
                reasons.append(
                    ReasonItem(
                        factor=factor,
                        title=label,
                        summary=f"Limited or missing evidence ({miss * 100:.0f}% of trip unobserved).",
                        delta_exposure=0.0,
                        status="unobserved" if miss >= 0.99 else "partial",
                        direction="uncertain",
                    )
                )
        if not reasons:
            reasons.append(
                ReasonItem(
                    factor="overall",
                    title="Evidence overview",
                    summary="Only the fastest route is shown; inspect hotspot segment before travel.",
                    delta_exposure=0.0,
                    status="observed",
                    direction="uncertain",
                )
            )
        return reasons[:3]

    # Sort by strongest absolute modeled exposure difference between fastest and lower-risk alternative.
    ranked = sorted(
        weights.keys(),
        key=lambda f: abs(fastest.factor_exposure[f] - alternative.factor_exposure[f]),
        reverse=True,
    )
    for factor in ranked[:3]:
        label = FACTOR_LABELS[factor]
        delta = alternative.factor_exposure[factor] - fastest.factor_exposure[factor]
        alt_miss = alternative.factor_missing_fraction[factor]
        fast_miss = fastest.factor_missing_fraction[factor]
        max_miss = max(alt_miss, fast_miss)

        if max_miss >= 0.99:
            status = "unobserved"
            direction = "uncertain"
            summary = "Unobserved on one or both routes; provisional prior (0.5) applied."
        elif max_miss > 0.20:
            status = "partial"
            if delta < -0.05:
                direction = "lower_modeled_exposure"
                summary = f"Some segments unobserved; lower modeled exposure ({delta:.2f} risk-min)."
            elif delta > 0.05:
                direction = "higher_modeled_exposure"
                summary = f"Some segments unobserved; slightly higher modeled exposure (+{delta:.2f} risk-min)."
            else:
                direction = "uncertain"
                summary = "Some segments unobserved; similar modeled exposure."
        else:
            status = "observed"
            if delta < -0.05:
                direction = "lower_modeled_exposure"
                summary = f"Lower modeled exposure ({delta:.2f} risk-min vs fastest)."
            elif delta > 0.05:
                direction = "higher_modeled_exposure"
                summary = f"Higher modeled exposure (+{delta:.2f} risk-min vs fastest)."
            else:
                direction = "uncertain"
                summary = "Similar modeled exposure across both routes."

        reasons.append(
            ReasonItem(
                factor=factor,
                title=label,
                summary=summary,
                delta_exposure=round(delta, 3),
                status=status,  # type: ignore[arg-type]
                direction=direction,  # type: ignore[arg-type]
            )
        )
    return reasons


def compare_routes(
    request: RouteCompareRequest,
    snapshot: LoadedSnapshot,
    settings: Settings,
    weather_snapshot: WeatherSnapshot | None = None,
) -> RouteCompareResponse:
    _check_pilot_bounds(request.origin, "Origin", settings, snapshot)
    _check_pilot_bounds(request.destination, "Destination", settings, snapshot)

    snap_orig = snap_to_nearest_node(
        snapshot.graph, request.origin.lat, request.origin.lon, settings.max_snap_distance_m
    )
    if snap_orig is None:
        raise CompareError(
            status_code=422,
            code="ORIGIN_TOO_FAR",
            message="Origin pin is too far from any modeled road node in the pilot area.",
        )

    snap_dest = snap_to_nearest_node(
        snapshot.graph, request.destination.lat, request.destination.lon, settings.max_snap_distance_m
    )
    if snap_dest is None:
        raise CompareError(
            status_code=422,
            code="DESTINATION_TOO_FAR",
            message="Destination pin is too far from any modeled road node in the pilot area.",
        )

    origin_node, _ = snap_orig
    dest_node, _ = snap_dest
    if origin_node == dest_node:
        raise CompareError(
            status_code=422,
            code="SAME_ORIGIN_DESTINATION",
            message="Origin and destination snap to the same junction. Choose pins further apart.",
        )

    use_limited = request.scenario == "limited_evidence"
    base_evidence = snapshot.limited_evidence_by_edge if use_limited else snapshot.evidence_by_edge
    live_weather_applied = False
    weather_warning: str | None = None

    # Overlay live Open-Meteo weather evidence (with TTL expiry & fallback) when available.
    if not use_limited and weather_snapshot is not None:
        if weather_snapshot.status in ("live", "stale") and weather_snapshot.hazard_value is not None:
            live_ev = FactorEvidence(
                factor="weather",
                value=weather_snapshot.hazard_value,
                quality=weather_snapshot.quality,
                is_expired=False,
                is_synthetic=False,
                observed_at=weather_snapshot.observed_at,
                expires_at=weather_snapshot.expires_at,
                source_id=weather_snapshot.source_id,
            )
            all_ids = set(base_evidence.keys()) | set(snapshot.edge_lookup.keys())
            evidence_map = {
                edge_id: {**base_evidence.get(edge_id, {}), "weather": live_ev}
                for edge_id in all_ids
            }
            live_weather_applied = True
            if weather_snapshot.status == "stale":
                weather_warning = f"Using cached weather ({weather_snapshot.condition}); quality degraded."
        else:
            evidence_map = base_evidence
            weather_warning = "Live weather unavailable; snapshot weather baseline used."
    else:
        evidence_map = base_evidence

    night = is_nighttime(request.departure_time)

    fastest, all_candidates, eligible = compute_candidate_routes(
        snapshot.graph,
        evidence_map,
        origin_node,
        dest_node,
        mode=request.mode,
        detour_cap=request.detour_cap,
        mu=settings.carre_mu_default,
        prior=settings.carre_prior,
        nighttime=night,
    )

    if fastest is None:
        raise CompareError(
            status_code=404,
            code="NO_ROUTE_FOUND",
            message=f"No connected {request.mode.replace('_', '-')} route was found between the selected pins.",
        )

    max_allowed_min = fastest.evaluation.travel_min * (1.0 + request.detour_cap)

    # Choose lowest exposure candidate among eligible alternatives distinct from fastest.
    alt_pool = [c for c in eligible if c.edge_keys != fastest.edge_keys]
    best_alt: PathCandidate | None = None
    if alt_pool:
        best_alt = min(alt_pool, key=lambda c: (c.evaluation.exposure_risk_min, c.evaluation.travel_min))
        # Only treat as lower-exposure if strictly lower modeled exposure than fastest.
        if best_alt.evaluation.exposure_risk_min >= fastest.evaluation.exposure_risk_min - 1e-6:
            best_alt = None

    warnings: list[str] = []
    if snapshot.snapshot_meta.get("is_synthetic", True):
        warnings.append("Synthetic demo snapshot: road risk proxies are illustrative only (not real crash or lighting data).")
    if live_weather_applied and weather_snapshot is not None:
        warnings.append(
            f"Live Open-Meteo weather applied: {weather_snapshot.condition}"
            + (f" ({weather_snapshot.temperature_c}°C)" if weather_snapshot.temperature_c is not None else "")
            + "."
        )
    if weather_warning:
        warnings.append(weather_warning)
    if request.mode in ("two_wheeler", "walk"):
        warnings.append(
            f"Provisional '{request.mode}' sensitivity profile active (beta scaffolding). Validate on a mode-specific graph before pilot."
        )
    if use_limited:
        warnings.append("Limited-evidence demo scenario active: lighting and incident observations are withheld.")
    if night:
        warnings.append("Evening/nighttime departure selected: lighting hazard sensitivity is elevated.")

    lower_risk_recommended = False
    badge_suppressed = False
    suppression_reason: str | None = None
    coverage_comparable = True
    confidence_gap = 0.0
    routes_out: list[RouteResult] = []

    fastest_ev_schema = _to_evidence_summary_schema(
        _compute_route_evidence_summary(
            fastest, snapshot, evidence_map, mode=request.mode, nighttime=night
        )
    )
    alt_ev_schema: RouteEvidenceSummarySchema | None = None
    if best_alt is not None:
        alt_ev_schema = _to_evidence_summary_schema(
            _compute_route_evidence_summary(
                best_alt, snapshot, evidence_map, mode=request.mode, nighttime=night
            )
        )

    fastest_insufficient = fastest_ev_schema.evidence_status == "insufficient_evidence"
    fastest_uncertain = (
        fastest.evaluation.confidence < settings.confidence_min_threshold
        or fastest_insufficient
    )
    if fastest_uncertain:
        badge_suppressed = True
        if fastest.evaluation.confidence < settings.confidence_min_threshold:
            suppression_reason = (
                f"Evidence confidence ({fastest.evaluation.confidence:.0f}/100) is below the "
                f"{settings.confidence_min_threshold:.0f}/100 minimum threshold."
            )
        else:
            suppression_reason = (
                f"Insufficient evidence ({fastest_ev_schema.evidence_confidence_score:.0f}/100 confidence, "
                f"{(1.0 - fastest_ev_schema.components.coverage) * 100:.0f}% missing factor coverage)."
            )
        warnings.append(suppression_reason)

    primary_ev_schema = fastest_ev_schema
    if best_alt is not None:
        can_rec, comp_ok, reason_txt, conf_gap = evaluate_comparability(
            fastest.evaluation,
            best_alt.evaluation,
            min_confidence=settings.confidence_min_threshold,
            confidence_gap_tolerance=settings.confidence_comparability_gap,
            coverage_gap_tolerance=settings.evidence_coverage_gap_threshold,
        )
        if fastest_insufficient or (alt_ev_schema and alt_ev_schema.evidence_status == "insufficient_evidence"):
            can_rec = False
            reason_txt = reason_txt or "Insufficient evidence to produce a reliable lower-risk recommendation."
        coverage_comparable = comp_ok
        confidence_gap = conf_gap

        if can_rec:
            lower_risk_recommended = True
            primary_ev_schema = alt_ev_schema or fastest_ev_schema
            routes_out.append(
                _to_route_result(
                    fastest,
                    snapshot,
                    kind="fastest",
                    label="Fastest",
                    fastest_min=fastest.evaluation.travel_min,
                    eligible=True,
                    uncertain=False,
                    mode=request.mode,
                    evidence_summary=fastest_ev_schema,
                )
            )
            routes_out.append(
                _to_route_result(
                    best_alt,
                    snapshot,
                    kind="lower_estimated_risk",
                    label="Lower estimated risk",
                    fastest_min=fastest.evaluation.travel_min,
                    eligible=True,
                    uncertain=False,
                    mode=request.mode,
                    evidence_summary=alt_ev_schema,
                )
            )
            time_delta = best_alt.evaluation.travel_min - fastest.evaluation.travel_min
            exp_delta = best_alt.evaluation.exposure_risk_min - fastest.evaluation.exposure_risk_min
            exp_pct = (
                (exp_delta / fastest.evaluation.exposure_risk_min) * 100.0
                if fastest.evaluation.exposure_risk_min > 0
                else 0.0
            )
            reasons = _build_reasons(fastest.evaluation, best_alt.evaluation, mode=request.mode)
            hotspot = _find_hotspot(best_alt, snapshot)
        else:
            badge_suppressed = True
            suppression_reason = reason_txt
            warnings.append(reason_txt or "Lower-risk recommendation suppressed due to evidence quality.")
            routes_out.append(
                _to_route_result(
                    fastest,
                    snapshot,
                    kind="fastest",
                    label="Fastest available route",
                    fastest_min=fastest.evaluation.travel_min,
                    eligible=True,
                    uncertain=True,
                    mode=request.mode,
                    evidence_summary=fastest_ev_schema,
                )
            )
            time_delta = 0.0
            exp_delta = 0.0
            exp_pct = 0.0
            reasons = _build_reasons(fastest.evaluation, None, mode=request.mode)
            hotspot = _find_hotspot(fastest, snapshot)
    else:
        if not badge_suppressed:
            suppression_reason = (
                "No eligible lower-estimated-risk alternative exists within the chosen "
                f"{int(round(request.detour_cap * 100))}% detour limit."
            )
            warnings.append(suppression_reason)
        routes_out.append(
            _to_route_result(
                fastest,
                snapshot,
                kind="fastest",
                label="Fastest available route" if fastest_uncertain else "Fastest",
                fastest_min=fastest.evaluation.travel_min,
                eligible=True,
                uncertain=fastest_uncertain,
                mode=request.mode,
                evidence_summary=fastest_ev_schema,
            )
        )
        time_delta = 0.0
        exp_delta = 0.0
        exp_pct = 0.0
        reasons = _build_reasons(fastest.evaluation, None, mode=request.mode)
        hotspot = _find_hotspot(fastest, snapshot)

    u_orig = snapshot.graph.nodes[origin_node]
    u_dest = snapshot.graph.nodes[dest_node]
    meta = snapshot.snapshot_meta
    snap_info = SnapshotInfo(
        id=str(meta["id"]),
        graph_version=str(meta["graph_version"]),
        evidence_version=str(meta["evidence_version"]),
        created_at=str(meta["created_at"]),
        model_version=str(meta.get("model_version", settings.model_version)),
        data_mode="demo" if meta.get("is_synthetic", True) else "observed",
        is_synthetic=bool(meta.get("is_synthetic", True)),
    )

    return RouteCompareResponse(
        disclaimer="Estimates only. Not a prediction of accident reduction or a safety guarantee.",
        data_mode=snap_info.data_mode,
        is_synthetic=snap_info.is_synthetic,
        is_nighttime_weighting=night,
        snapshot=snap_info,
        pilot_area=snapshot.pilot_area,
        snapped_origin=Coordinate(lat=float(u_orig["lat"]), lon=float(u_orig["lon"])),
        snapped_destination=Coordinate(lat=float(u_dest["lat"]), lon=float(u_dest["lon"])),
        routes=routes_out,
        comparison=ComparisonSummary(
            detour_cap=request.detour_cap,
            max_allowed_min=round(max_allowed_min, 2),
            lower_risk_recommended=lower_risk_recommended,
            badge_suppressed=badge_suppressed,
            suppression_reason=suppression_reason,
            time_delta_min=round(time_delta, 2),
            exposure_delta_risk_min=round(exp_delta, 2),
            exposure_delta_pct=round(exp_pct, 1),
            confidence_gap=round(confidence_gap, 1),
            coverage_comparable=coverage_comparable,
            candidates_evaluated=len(all_candidates),
            candidates_eligible=len(eligible),
        ),
        reasons=reasons,
        hotspot=hotspot,
        warnings=warnings,
        evidence_summary=primary_ev_schema,
    )
