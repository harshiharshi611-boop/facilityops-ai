// m4api.js - API calls for the Executive pages (Milestone 4)
export const API_BASE = (import.meta.env && import.meta.env.VITE_API_URL) || "http://127.0.0.1:8000";

async function request(method, path, params = {}) {
  const clean = Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "");
  const qs = new URLSearchParams(clean).toString();
  const res = await fetch(`${API_BASE}${path}${qs ? "?" + qs : ""}`, { method });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const j = await res.json();
      if (j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch (e) { /* keep the default message */ }
    throw new Error(msg);
  }
  return res.json();
}

const get = (path, params) => request("GET", path, params);
const X = "/api/executive";

export const exApi = {
  portfolio: () => get(`${X}/facilities-health`),
  overview: (f) => get(`${X}/overview`, { facility_id: f }),
  forecasts: (f) => get(`${X}/forecasts`, { facility_id: f }),
  insights: (f) => get(`${X}/insights`, { facility_id: f, limit: 8 }),
  recommendations: (f) => get(`${X}/recommendations`, { facility_id: f }),
  costSummary: (f) => get(`${X}/cost/summary`, { facility_id: f }),
  costBudget: (f) => get(`${X}/cost/budget`, { facility_id: f }),
  costOpps: (f, kind) => get(`${X}/cost/opportunities`, { facility_id: f, kind }),
  costVendors: (f) => get(`${X}/cost/vendors`, { facility_id: f }),
  costDaily: (f) => get(`${X}/cost/daily`, { facility_id: f }),
  alerts: (f, severity, status) => get(`${X}/alerts`, { facility_id: f, severity, status, limit: 60 }),
  alertsSummary: (f) => get(`${X}/alerts/summary`, { facility_id: f }),
  act: (id, action) => request("POST", `${X}/alerts/${id}/${action}`),
  tickets: (f) => get(`${X}/tickets`, { facility_id: f }),
  escalations: (f) => get(`${X}/escalations`, { facility_id: f }),
  operations: () => get(`${X}/operations`),
  reportUrl: (f) => `${API_BASE}${X}/report.html?facility_id=${f}`,
};

// Indian number format: 1214071 -> Rs 12,14,071
export const inr = (n) => (n === null || n === undefined ? "-" : "Rs " + Math.round(n).toLocaleString("en-IN"));
export const pretty = (t) => String(t).replace(/_/g, " ");