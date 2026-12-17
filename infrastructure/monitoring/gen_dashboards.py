"""Generates the Grafana dashboards (JSON) from compact definitions. Run: python gen_dashboards.py"""
import json
import pathlib

OUT = pathlib.Path(__file__).parent / "grafana" / "dashboards"


def panel(i, title, exprs, kind="timeseries", unit=None, w=12, h=8):
    x, y = (i % 2) * 12 if w == 12 else (i % 4) * 6, (i // (2 if w == 12 else 4)) * h
    p = {"id": i + 1, "title": title, "type": kind, "datasource": {"type": "prometheus", "uid": "prometheus"},
         "gridPos": {"x": x, "y": y, "w": w, "h": h},
         "targets": [{"refId": chr(65 + k), "expr": e, "legendFormat": lf} for k, (e, lf) in enumerate(exprs)],
         "fieldConfig": {"defaults": {"unit": unit} if unit else {}, "overrides": []}, "options": {}}
    return p


def dash(uid, title, panels):
    return {"uid": uid, "title": title, "tags": ["roados"], "timezone": "browser", "schemaVersion": 39, "refresh": "10s",
            "time": {"from": "now-1h", "to": "now"}, "panels": panels}


D = {
    "platform-overview": ("RoadOS - Platform overview", [
        ("Requests / s by service", [("sum by (service) (rate(roados_http_requests_total[1m]))", "{{service}}")], "reqps"),
        ("5xx error ratio", [("sum by (service) (rate(roados_http_requests_total{status=~\"5..\"}[5m])) / clamp_min(sum by (service) (rate(roados_http_requests_total[5m])),0.001)", "{{service}}")], "percentunit"),
        ("p95 latency", [("histogram_quantile(0.95, sum by (le, service) (rate(roados_http_request_duration_seconds_bucket[5m])))", "{{service}}")], "s"),
        ("Shipment transitions / min", [("sum by (to_status) (increase(roados_shipment_transitions_total[1m]))", "{{to_status}}")], None),
        ("GPS points / s", [("sum by (source) (rate(roados_gps_points_total[1m]))", "{{source}}")], None),
        ("Incidents reported (1h)", [("sum by (severity) (increase(roados_incidents_reported_total[1h]))", "{{severity}}")], None),
    ]),
    "service-health": ("RoadOS - Microservice health", [
        ("Up", [("up{job=~\"roados-.*\"}", "{{job}}")], None),
        ("Requests by route (top)", [("topk(10, sum by (route) (rate(roados_http_requests_total[5m])))", "{{route}}")], "reqps"),
        ("Errors by route", [("sum by (route, status) (rate(roados_http_requests_total{status=~\"[45]..\"}[5m]))", "{{route}} {{status}}")], "reqps"),
        ("DB connections in use", [("roados_db_pool_checked_out", "{{service}}")], None),
        ("p50 / p99 latency", [("histogram_quantile(0.5, sum by (le) (rate(roados_http_request_duration_seconds_bucket[5m])))", "p50"),
                                ("histogram_quantile(0.99, sum by (le) (rate(roados_http_request_duration_seconds_bucket[5m])))", "p99")], "s"),
        ("Background jobs", [("sum by (job, outcome) (increase(roados_worker_job_runs_total[5m]))", "{{job}} {{outcome}}")], None),
    ]),
    "kubernetes": ("RoadOS - Kubernetes infrastructure", [
        ("CPU by pod", [("sum by (pod) (rate(container_cpu_usage_seconds_total{namespace=\"roados\",container!=\"\"}[2m]))", "{{pod}}")], None),
        ("Memory by pod", [("sum by (pod) (container_memory_working_set_bytes{namespace=\"roados\",container!=\"\"})", "{{pod}}")], "bytes"),
        ("Container restarts", [("sum by (pod) (kube_pod_container_status_restarts_total{namespace=\"roados\"})", "{{pod}}")], None),
        ("Ready replicas", [("kube_deployment_status_replicas_ready{namespace=\"roados\"}", "{{deployment}}")], None),
        ("HPA desired replicas", [("kube_horizontalpodautoscaler_status_desired_replicas{namespace=\"roados\"}", "{{horizontalpodautoscaler}}")], None),
        ("Pod phase", [("sum by (phase) (kube_pod_status_phase{namespace=\"roados\"})", "{{phase}}")], None),
    ]),
    "kafka-events": ("RoadOS - Event processing", [
        ("Outbox backlog", [("roados_outbox_backlog", "backlog")], None),
        ("Events published / s", [("sum by (bus) (rate(roados_events_published_total[1m]))", "{{bus}}")], None),
        ("Events consumed by outcome", [("sum by (consumer, outcome) (rate(roados_events_consumed_total[1m]))", "{{consumer}} {{outcome}}")], None),
        ("Consumer lag", [("sum by (consumer) (roados_kafka_consumer_lag)", "{{consumer}}")], None),
        ("Event end-to-end latency p95", [("histogram_quantile(0.95, sum by (le, consumer) (rate(roados_event_end_to_end_seconds_bucket[5m])))", "{{consumer}}")], "s"),
        ("Dead letters", [("sum by (consumer, event_type) (increase(roados_dead_letters_total[1h]))", "{{consumer}} {{event_type}}")], None),
    ]),
    "gps-ingestion": ("RoadOS - GPS ingestion", [
        ("Points / s by source", [("sum by (source) (rate(roados_gps_points_total{outcome=\"accepted\"}[1m]))", "{{source}}")], None),
        ("Rejected / late points", [("sum by (outcome) (rate(roados_gps_points_total{outcome!=\"accepted\"}[5m]))", "{{outcome}}")], None),
        ("Batch ingest latency p95", [("histogram_quantile(0.95, sum by (le) (rate(roados_gps_ingest_seconds_bucket[5m])))", "p95")], "s"),
        ("Detections", [("sum by (type) (increase(roados_tracking_detections_total[15m]))", "{{type}}")], None),
        ("Raw stream consumer lag", [("roados_kafka_consumer_lag{consumer=\"tracking-ingest\"}", "lag")], None),
        ("Tracking service request rate", [("sum(rate(roados_http_requests_total{service=\"roados-tracking\"}[1m]))", "req/s")], "reqps"),
    ]),
    "shipment-operations": ("RoadOS - Shipment operations", [
        ("Transitions by status (15m)", [("sum by (to_status) (increase(roados_shipment_transitions_total[15m]))", "{{to_status}}")], None),
        ("Rejected operations", [("sum by (reason) (increase(roados_shipment_operation_failures_total[15m]))", "{{reason}}")], None),
        ("Assignment saga outcomes", [("sum by (outcome) (increase(roados_saga_outcomes_total[1h]))", "{{outcome}}")], None),
        ("Delays detected", [("increase(roados_tracking_detections_total{type=\"DELAY\"}[1h])", "delays")], None),
        ("Notification deliveries", [("sum by (channel, outcome) (increase(roados_notification_deliveries_total[15m]))", "{{channel}} {{outcome}}")], None),
        ("Deliveries completed (1h)", [("increase(roados_shipment_transitions_total{to_status=\"DELIVERED\"}[1h])", "delivered")], None),
    ]),
    "roadside": ("RoadOS - Roadside incidents", [
        ("Incidents by category (24h)", [("sum by (category) (increase(roados_incidents_reported_total[24h]))", "{{category}}")], None),
        ("Incidents by severity (24h)", [("sum by (severity) (increase(roados_incidents_reported_total[24h]))", "{{severity}}")], None),
        ("Provider response time p50/p90", [("histogram_quantile(0.5, sum by (le) (rate(roados_roadside_response_seconds_bucket[1h])))", "p50"),
                                             ("histogram_quantile(0.9, sum by (le) (rate(roados_roadside_response_seconds_bucket[1h])))", "p90")], "s"),
        ("Breakdown detections", [("increase(roados_tracking_detections_total{type=~\"STATIONARY|GPS_LOST\"}[1h])", "{{type}}")], None),
    ]),
}

OUT.mkdir(parents=True, exist_ok=True)
for uid, (title, ps) in D.items():
    panels = [panel(i, t, e, unit=u) for i, (t, e, u) in enumerate(ps)]
    (OUT / f"{uid}.json").write_text(json.dumps(dash(f"roados-{uid}", title, panels), indent=2))
print(f"wrote {len(D)} dashboards to {OUT}")
