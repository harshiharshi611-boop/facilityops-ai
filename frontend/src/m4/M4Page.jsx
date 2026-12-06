// M4Page.jsx - wrapper used by every Executive page (styles + banner)
import React from "react";
import "../m3/m3.css";
import "./m4.css";

export default function M4Page({ children }) {
  return (
    <div className="m3-root">
      <div className="m3-banner">Simulated data. Health scores and ROI use stated assumptions. Savings marked Estimate are not measured.</div>
      <div className="m3-page">{children}</div>
    </div>
  );
}