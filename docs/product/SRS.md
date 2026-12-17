# Software requirements specification (summary)

Detailed behaviour is specified by the code and its tests; this document maps requirements to implementation.

## Functional requirements

| ID | Requirement | Implementation | Verified by |
|---|---|---|---|
| FR-ID | Registration, login/logout, refresh, e-mail verification, password reset, sessions, invitations, multi-role memberships, org approval | identity, organizations | test_identity, test_tenant_isolation |
| FR-CRM | Customers, contacts, contracts with customer-specific pricing, credit limits, activity | customers | test_freight_marketplace (CRM link), UI |
| FR-MKT | Freight requests with all cargo/vehicle/handling attributes; eligibility; notifications; quotations, counter/revise/withdraw; comparison; idempotent acceptance → booking; others closed; ratings | freight, shipments | test_freight_marketplace, scenario 3 |
| FR-SHP | 22-state lifecycle with legal transitions per actor; timeline; documents; POD; charges; cancellation; disputes; recipient tracking | shipments | test_shipment_state_machine, test_dispatch |
| FR-FLT | Vehicles, trailers, documents/expiry, inspections, status history, availability, utilisation/downtime | fleet | test_maintenance, test_dispatch, UI |
| FR-DRV | Drivers, licences (LTV/HTV/PSV) and expiry, availability windows, documents, performance, app login | drivers | test_dispatch |
| FR-DSP | Explainable matching; assignment with eligibility, concurrency protection and saga; driver accept/reject; trip lifecycle; reassignment with confirmation; exceptions | dispatch | test_dispatch, test_roadside |
| FR-GPS | Validated ingestion with source labels; latest position (late-safe); history; deviation, stationary, signal loss, geofences; simulation profiles | tracking, simulation | test_tracking, scenario 5, compose drill A |
| FR-RTE | Routes, alternatives, distance, ETA with explicit basis | routing | unit checks, UI |
| FR-RSA | Incident reporting (offline-safe), configurable priority, escalation, PostGIS provider matching, quotes with approval limit, progress, repair orders, evidence, resolution paths | roadside | test_roadside, scenario 2 |
| FR-MNT | Schedules, work orders, parts/labour, odometer, fuel efficiency, configurable alerts | maintenance | test_maintenance, scenario 4 |
| FR-BIL | Invoices with tax and approved extras, payments (recorded/simulated), refunds, settlements, double-entry ledger, reports, dispute holds | billing | test_billing |
| FR-NTF | In-app + e-mail per preferences, async delivery with retries and dead letters | notifications | test_events |
| FR-ANL | Dashboards per org type from live records; demo data flagged | analytics | UI, e2e |

## Non-functional requirements

| NFR | Target / approach |
|---|---|
| Security | See `docs/architecture/SECURITY.md` |
| Reliability | Outbox + idempotent consumers + retries/DLQ; saga compensation; exclusion constraints; drills in `docs/operations/FAILURE_DRILLS.md` |
| Scalability | Stateless API/tracking pods with HPAs; GPS via Kafka with batch persistence into monthly partitions; Redis for hot reads |
| Observability | Prometheus metrics, 7 Grafana dashboards, 8 alert rules, JSON logs to Loki, OTel traces, correlation IDs |
| Maintainability | Modular monolith with enforced boundaries; generated docs; CI with lint, tests, scans, IaC validation |
| Portability | Docker Compose, kind/Helm, Terraform for AWS; configuration via environment only |
| Usability | Role-aware navigation; mobile-first driver app with large controls and offline queue |
