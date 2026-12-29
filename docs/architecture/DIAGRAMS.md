# ATLAS diagrams

All diagrams describe implemented components only. Generated diagrams: ER diagram in `../database/SCHEMA.md`,
shipment state machine in `SHIPMENT_LIFECYCLE.md`. Runtime component diagram: `ARCHITECTURE.md` §3.

## Service dependency (module → module calls through `service.py`)

```mermaid
flowchart TD
  identity --> organizations
  organizations --> routing
  freight --> shipments
  freight --> customers
  freight --> fleet
  shipments --> dispatch
  shipments --> freight
  shipments --> customers
  shipments --> tracking
  dispatch --> shipments
  dispatch --> fleet
  dispatch --> drivers
  dispatch --> tracking
  dispatch --> routing
  dispatch --> maintenance
  tracking --> dispatch
  tracking --> shipments
  roadside --> fleet
  roadside --> drivers
  roadside --> dispatch
  roadside --> shipments
  roadside --> tracking
  roadside --> maintenance
  roadside --> billing
  maintenance --> fleet
  maintenance --> billing
  billing --> shipments
  notifications --> organizations
  analytics -.reads.-> shipments & fleet & billing & roadside
```

## Event flow (outbox → Kafka → consumer groups)

```mermaid
flowchart LR
  subgraph Producers["Producers (same transaction as the change)"]
    F[freight] & S[shipments] & D[dispatch] & T[tracking] & R[roadside] & M[maintenance] & B[billing] & O[organizations]
  end
  OB[(outbox_events)]
  REL[worker: outbox relay]
  subgraph Kafka["Redpanda / Kafka"]
    TOP["roados.&lt;module&gt;.events<br/>key = aggregate id"]
    RAW[roados.tracking.raw]
    DLQ[roados.dlq]
  end
  subgraph Consumers["Consumer groups (idempotent)"]
    CN[notifications] & CB[billing] & CD[dispatch] & CS[shipments]
  end
  F & S & D & T & R & M & B & O --> OB --> REL --> TOP
  TOP --> CN & CB & CD & CS
  CN & CB & CD & CS -->|after 5 failed attempts| DLQ
  GPS[devices / simulator] -->|POST /tracking/locations| RAW -->|tracking service batch consumer| T
```

Key flows: `VehicleBreakdownReported` → shipments (INCIDENT_REPORTED) + notifications; `RouteDeviationDetected` /
`StationaryVehicleDetected` / `GpsSignalLost` → dispatch (trip exceptions) + notifications; `ShipmentCompleted` →
billing (invoice) + notifications; `ShipmentCancelled` → dispatch (release trip); `VehicleStatusChanged` →
dispatch (flag affected trips); `DisputeOpened/Resolved` → billing (hold/release).

## Freight marketplace sequence

```mermaid
sequenceDiagram
  actor C as Shipper
  participant API as ATLAS API
  participant DB as PostgreSQL
  participant W as Worker / Kafka
  actor P as Carriers
  C->>API: POST /shipments (DRAFT)
  C->>API: POST /freight-requests
  API->>DB: eligible carriers = ACTIVE + service area covers pickup (ST_DWithin) + capable vehicle
  API->>DB: shipment REQUESTED, recipients, outbox FreightRequestCreated
  W-->>P: in-app + e-mail notifications
  P->>API: POST /freight-requests/{id}/offers (submit / revise)
  API->>DB: offer + negotiation event, shipment QUOTATION_PENDING
  W-->>C: "New quotation received"
  C->>API: GET /freight-requests/{id} (comparison, lowest flagged)
  C->>API: POST /offers/{id}/accept + Idempotency-Key
  API->>DB: lock request, offer ACCEPTED, others REJECTED, booking, shipment OFFER_ACCEPTED→BOOKED→AWAITING_ASSIGNMENT
  W-->>P: winner "accepted", others "not selected"
```

## Assignment saga

```mermaid
sequenceDiagram
  actor D as Dispatcher
  participant S as dispatch.assign()
  participant DB as PostgreSQL
  D->>S: POST /trips (shipment, vehicle, driver, window)
  S->>DB: validate eligibility, create saga RUNNING
  S->>DB: step 1 reserve_vehicle (EXCLUDE constraint) - commit
  S->>DB: step 2 reserve_driver (EXCLUDE constraint) - commit
  S->>DB: step 3 create_trip, stops, routes, geofences, shipment ASSIGNED, outbox ShipmentAssigned - commit
  alt any step fails
    S->>DB: release driver reservation, release vehicle reservation (reverse order)
    S->>DB: saga COMPENSATED; shipment still AWAITING_ASSIGNMENT
    S-->>D: 409 (double booking) / 422 (not eligible) / 503 ASSIGNMENT_ROLLED_BACK
  end
```

## Roadside assistance sequence

```mermaid
sequenceDiagram
  actor Dr as Driver (PWA)
  participant API as ATLAS API
  participant W as Worker / Kafka
  actor Di as Dispatcher
  actor Pr as Roadside provider
  Dr->>API: POST /incidents (category, flags, client_id)
  API->>API: location = phone GPS or last known; priority rules → severity
  API->>API: vehicle BREAKDOWN, outbox VehicleBreakdownReported
  W->>API: shipments consumer → shipment INCIDENT_REPORTED
  W->>API: dispatch consumer → trip exception BREAKDOWN
  W-->>Di: notification (CRITICAL escalates to owners)
  Di->>API: GET /incidents/{id}/providers (verified, available, in range, nearest first, cost estimate)
  Di->>API: POST /incidents/{id}/roadside-requests (1-5 providers)
  W-->>Pr: "New roadside job"
  Pr->>API: accept with ETA + quote
  alt quote > carrier approval limit
    Di->>API: approve / reject quote
  end
  Pr->>API: EN_ROUTE → ARRIVED → IN_PROGRESS → complete (work, parts, labour)
  API->>API: repair order; provider invoice + settlement + ledger (if within approved amount)
  Di->>API: resolve: REPAIRED_ON_SITE → vehicle IN_TRANSIT, shipment resumes / TOWED → work order / REPLACEMENT_VEHICLE → load reassigned
```

## Deployment — local (Docker Compose)

```mermaid
flowchart LR
  subgraph default["docker compose up -d"]
    pg[(postgis:16)] & rd[(redis)] & rp[(redpanda)] & s3[(seaweedfs S3)] & mp[mailpit]
  end
  subgraph app["--profile app"]
    gw[gateway :8080] --> api & tr[tracking]
    wk[worker] & sim[simulator]
    mig[migrate job]
  end
  subgraph obs["--profile observability"]
    prom[prometheus :59090] & graf[grafana :53000] & loki & promtail & jaeger[jaeger :56686]
  end
  subgraph routing["--profile routing"]
    osrm[osrm :55000 + Pakistan OSM extract]
  end
```

## Deployment — Kubernetes / AWS (infrastructure)

```mermaid
flowchart TB
  user((Users / devices)) -->|HTTP| alb[Application Load Balancer<br/>AWS Load Balancer Controller]
  subgraph vpc["ap-southeast-2 (Sydney): VPC 10.40.0.0/16 (2 AZs)"]
    subgraph eks["EKS (managed node group, on-demand m7i-flex.large x2, scalable to 0)"]
      web[roados-web x2<br/>gateway] --> apip[roados-api x2-6 HPA]
      web --> trk[roados-tracking x2-8 HPA]
      wkr[roados-worker]
      simp[roados-simulator]
      rpk[(Redpanda single broker)]
      job[migrate Job - helm hook]
    end
    rds[(RDS PostgreSQL 16 + PostGIS<br/>db.t4g.micro, private)]
    ec[(ElastiCache Redis<br/>cache.t4g.micro, TLS)]
  end
  alb --> web
  apip & trk & wkr --> rds & ec
  apip --> s3[(S3 documents<br/>encrypted, private)]
  eks -.IRSA.-> s3 & sm[Secrets Manager]
  ecr[(ECR images)] --> eks
  gh[GitHub Actions<br/>OIDC role] --> ecr & eks
  eks --> cw[CloudWatch logs]
```
