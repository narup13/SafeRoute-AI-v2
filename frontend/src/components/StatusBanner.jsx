import React from "react";
import { AlertTriangle, Info, WifiOff } from "lucide-react";

/**
 * StatusBanner — communicates synthetic vs observed mode, stale/limited evidence, offline, or API error.
 */
export default function StatusBanner({ tone = "info", title, message, action }) {
  const Icon =
    tone === "danger" ? WifiOff : tone === "amber" ? AlertTriangle : Info;
  const cls =
    tone === "danger" ? "banner danger" : tone === "amber" ? "banner amber" : "banner";

  return (
    <div className={cls} role={tone === "danger" ? "alert" : "status"}>
      <Icon size={18} style={{ flexShrink: 0, marginTop: 2 }} aria-hidden="true" />
      <div style={{ flex: 1 }}>
        {title && <div className="banner-title">{title}</div>}
        <div>{message}</div>
        {action && <div style={{ marginTop: 8 }}>{action}</div>}
      </div>
    </div>
  );
}
