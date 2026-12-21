import React, { useEffect, useRef, useState } from "react";
import { MapPin, Search } from "lucide-react";
import { searchPlaces } from "../api/client.js";

/**
 * Debounced place-search autocomplete backed by /api/v1/geocode (local landmarks -> Photon -> Nominatim).
 */
export default function PlaceSearchInput({ id, placeholder, onSelect }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const boxRef = useRef(null);

  useEffect(() => {
    const handleOutside = (e) => {
      if (boxRef.current && !boxRef.current.contains(e.target)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutside);
    return () => document.removeEventListener("mousedown", handleOutside);
  }, []);

  useEffect(() => {
    const trimmed = query.trim();
    if (trimmed.length < 2) {
      setResults([]);
      setOpen(false);
      return;
    }
    const timer = setTimeout(async () => {
      setLoading(true);
      try {
        const data = await searchPlaces(trimmed);
        setResults(Array.isArray(data?.results) ? data.results : []);
        setOpen(true);
      } catch {
        setResults([]);
      } finally {
        setLoading(false);
      }
    }, 300);
    return () => clearTimeout(timer);
  }, [query]);

  const handleChoose = (item) => {
    setQuery(item.name);
    setOpen(false);
    onSelect({ lat: item.lat, lon: item.lon, label: item.name });
  };

  return (
    <div className="autocomplete-wrap" ref={boxRef}>
      <div className="search-input-box">
        <Search size={15} className="search-icon" aria-hidden="true" />
        <input
          id={id}
          type="text"
          className="input-control search-input"
          placeholder={placeholder}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onFocus={() => {
            if (results.length > 0) setOpen(true);
          }}
          autoComplete="off"
        />
      </div>
      {open && (loading || results.length > 0) && (
        <ul className="autocomplete-list" role="listbox">
          {loading && <li className="autocomplete-empty">Searching…</li>}
          {!loading &&
            results.map((item) => (
              <li key={item.id} role="option">
                <button
                  type="button"
                  className="autocomplete-item"
                  onClick={() => handleChoose(item)}
                >
                  <MapPin size={14} style={{ color: "#087D79", flexShrink: 0, marginTop: 2 }} />
                  <div>
                    <div className="ac-name">{item.name}</div>
                    <div className="ac-sub">
                      {item.subtitle} · <em>{item.source}</em>
                    </div>
                  </div>
                </button>
              </li>
            ))}
        </ul>
      )}
    </div>
  );
}
