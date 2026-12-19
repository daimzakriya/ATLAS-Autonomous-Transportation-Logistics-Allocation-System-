"""Builds the ATLAS cloud computing project report (HTML -> A4 PDF via headless Chromium).

    python docs/report/build_report.py <assetsDir> <out.pdf>

<assetsDir> holds the screenshots, diagrams and AWS captures (see docs/demo/*.mjs for how they are produced).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

A = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
fig_no = 0


def img(name: str, caption: str, cls: str = "") -> str:
    global fig_no
    fig_no += 1
    return (f'<figure class="{cls}"><img src="{(A / name).as_uri()}"><figcaption><b>Figure {fig_no}.</b> {caption}'
            f'</figcaption></figure>')


def chapter(num: str, kicker: str, title: str, body: str) -> str:
    brk = " brk" if num in ("Contents", "03", "05", "08", "11") and title not in BRK_SKIP else ""
    return f'<section class="page{brk}"><div class="kicker">{num} · {kicker}</div><h1>{title}</h1>{body}</section>'


BRK_SKIP = {"Control tower", "Dispatch and trips", "Shipments and the marketplace", "Marketplace, fleet and drivers", "Vehicles, drivers and maintenance", "Roadside assistance", "Finance", "Customers, drivers and settings", "What the load test found"}


def tiles(items: list[tuple[str, str]]) -> str:
    return '<div class="tiles">' + "".join(f'<div class="tile"><div class="n">{n}</div><div class="t">{t}</div></div>'
                                         for n, t in items) + "</div>"


def callout(html: str) -> str:
    return f'<div class="callout">{html}</div>'


def table(head: list[str], rows: list[list[str]]) -> str:
    h = "".join(f"<th>{c}</th>" for c in head)
    b = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>"


def screen(name: str, title: str, what: str, how: list[str], caption: str) -> str:
    steps = "".join(f"<li>{s}</li>" for s in how)
    return (f'<div class="screen"><h2>{title}</h2><p>{what}</p>{img(name, caption)}'
            f'<div class="how"><b>How to use it</b><ul>{steps}</ul></div></div>')


CSS = """
@page { size: A4; }
* { box-sizing: border-box; }
body { margin: 0; font-family: "Segoe UI", "Inter", system-ui, sans-serif; color: #1c2333; font-size: 10.5pt; line-height: 1.5; }
.page { padding: 2mm 6mm 0; margin-top: 7mm; }
.page.brk { page-break-before: always; margin-top: 0; }
.cover { background: #000; color: #fff; padding: 18mm 16mm; height: 268mm; overflow: hidden; position: relative; border-radius: 4mm; }
.cover .top { display: flex; justify-content: space-between; align-items: center; }
.cover .top img.giki { width: 26mm; }
.cover .top span { color: #9aa6bf; font-size: 10pt; text-align: right; }
.cover img.logo { width: 92mm; margin: 14mm 0 4mm -6mm; }
.cover h1 { font-size: 28pt; line-height: 1.12; margin: 0 0 6mm; font-weight: 800; letter-spacing: -0.5pt; }
.cover h1 mark { background: #f2c94c; color: #000; padding: 0 3mm; border-radius: 2mm; }
.cover p.lead { color: #c3cbe0; font-size: 12.5pt; max-width: 150mm; }
.cover img.shot { width: 100%; height: 56mm; object-fit: cover; object-position: top; border-radius: 3mm; margin-top: 7mm; border: 1px solid #2a3348; }
.cover .meta { position: absolute; bottom: 12mm; left: 16mm; right: 16mm; display: flex; justify-content: space-between; color: #9aa6bf; font-size: 9.5pt; border-top: 1px solid #2a3348; padding-top: 4mm; }
.kicker { color: #b8860b; font-weight: 700; font-size: 9pt; letter-spacing: 1.2pt; text-transform: uppercase; }
h1 { font-size: 24pt; margin: 1mm 0 5mm; letter-spacing: -0.3pt; }
h2 { font-size: 14pt; margin: 6mm 0 2mm; }
h3 { font-size: 11pt; margin: 4mm 0 1mm; }
p { margin: 1.5mm 0 2.5mm; }
.toc div { display: flex; gap: 6mm; padding: 2.4mm 0; border-bottom: 1px solid #e6e9f0; font-size: 11pt; }
.toc div b { color: #b8860b; width: 9mm; }
.toc div span:last-child { margin-left: auto; color: #8a93a8; }
.tiles { display: flex; border: 1px solid #e1e5ee; border-radius: 3mm; margin: 5mm 0; }
.tile { flex: 1; padding: 4mm; border-right: 1px solid #e1e5ee; }
.tile:last-child { border-right: 0; }
.tile .n { font-size: 19pt; font-weight: 800; letter-spacing: -0.5pt; }
.tile .t { color: #5d6780; font-size: 8.8pt; line-height: 1.35; }
.cols { display: flex; gap: 8mm; }
.cols > div { flex: 1; }
.callout { background: #fff8e1; border-left: 3px solid #f2c94c; padding: 3.5mm 5mm; margin: 4mm 0; border-radius: 0 2mm 2mm 0; font-size: 10pt; }
figure { margin: 3mm 0 4mm; page-break-inside: avoid; }
figure img { width: 100%; max-height: 120mm; object-fit: contain; background: #f4f6fa; border: 1px solid #dfe3ec; border-radius: 2mm; display: block; }
figure.phone { display: inline-block; width: 31%; margin-right: 2%; vertical-align: top; }
figure.phone:last-of-type { margin-right: 0; }
figure.phone img { height: 112mm; width: 100%; object-fit: contain; background: #f4f6fa; }
figure.half img { height: 92mm; width: 100%; object-fit: contain; background: #f4f6fa; }
figure.half { display: inline-block; width: 49%; vertical-align: top; margin-right: 2%; } figure.half:nth-of-type(2n) { margin-right: 0; }
figure.tall img { max-height: 150mm; width: auto; max-width: 100%; display: block; margin: 0 auto; }
figcaption { color: #6b7590; font-size: 8.5pt; margin-top: 1.2mm; }
table { width: 100%; border-collapse: collapse; margin: 3mm 0 4mm; font-size: 9.5pt; page-break-inside: avoid; }
th { text-align: left; color: #5d6780; font-weight: 600; border-bottom: 2px solid #e1e5ee; padding: 2mm 2.5mm; }
td { border-bottom: 1px solid #eef0f5; padding: 2mm 2.5mm; vertical-align: top; }
td.good, .good { color: #138a4a; font-weight: 700; } .bad { color: #c0392b; font-weight: 600; }
.screen { margin-bottom: 3mm; }
.screen figure img { height: 98mm; width: 100%; object-fit: contain; }
.how { background: #f6f8fb; border-radius: 2mm; padding: 2.5mm 4mm; font-size: 9.5pt; }
.how ul { margin: 1mm 0 0; padding-left: 5mm; }
pre { background: #0d1117; color: #d6deeb; padding: 3mm 4mm; border-radius: 2mm; font-size: 7.8pt; line-height: 1.4; overflow: hidden; white-space: pre-wrap; }
.foot { position: absolute; bottom: 9mm; left: 18mm; right: 18mm; display: flex; justify-content: space-between; color: #9aa3b8; font-size: 8pt; border-top: 1px solid #eef0f5; padding-top: 2mm; }
ul { margin: 1mm 0 3mm; padding-left: 5mm; } li { margin: 0.6mm 0; }
"""

LIVE = "roados-staging-…ap-southeast-2.elb.amazonaws.com"
REPO = "github.com/daimzakriya/ATLAS-Autonomous-Transportation-Logistics-Allocation-System-"

cover = f"""<section class="cover">
<div class="top"><img class="giki" src="{(A / 'giki-logo.png').as_uri()}"><span>Cloud Computing · Course Project Report<br>Ghulam Ishaq Khan Institute of Engineering Sciences and Technology</span></div>
<img class="logo" src="{(A / 'atlas-logo.webp').as_uri()}">
<h1>Every load, truck and breakdown,<br><mark>on one cloud platform.</mark></h1>
<p class="lead">ATLAS (Autonomous Transportation, Logistics &amp; Allocation System) books freight, dispatches and tracks trucks,
rescues broken-down vehicles and invoices the work, as a multi-tenant SaaS deployed on AWS with Terraform, EKS and Helm.</p>
<img class="shot" src="{(A / 'control-tower-truck.jpg').as_uri()}">
<div class="meta"><span>Daim Zakriya</span><span>Deployed on AWS · ap-southeast-2 (Sydney)</span><span>December 2026</span></div>
</section>"""

toc_items = ["Project at a glance", "The problem and the solution", "System architecture", "Inside the platform: design",
             "Product guide: every interface", "Driver app and public tracking", "Platform administration",
             "AWS deployment", "AWS Console walkthrough", "Kubernetes operations and monitoring",
             "Performance on AWS: load test", "Security, reliability and testing", "Cost, limitations and next steps"]
toc = chapter("Contents", "Report", "What's inside", '<div class="toc">' + "".join(
    f'<div><b>{i:02d}</b><span>{t}</span><span></span></div>' for i, t in enumerate(toc_items, 1)) + "</div>"
    + "<h2>At a glance</h2>" + tiles([("3", "products: FreightOS, FleetOS, RoadAssist"), ("16", "domain modules in one API"),
                                      ("22", "shipment states, enforced on every change"), ("0", "errors at 117 req/s on AWS EKS")])
    + """<div class="cols"><div><h3>What it answers</h3><p>Which truck should carry this load, and why? Where is every truck right
now, and is any of them off route, stuck or late? A truck broke down: who can reach it fastest and cheapest? What do we invoice
when the load is delivered?</p></div><div><h3>Who it is for</h3><p>Shippers who need loads moved, carriers who run fleets
(owners, dispatchers, fleet managers, finance), drivers on the road, roadside providers, recipients waiting for a delivery,
and the platform operator.</p></div></div>"""
    + callout(f"<b>Try it.</b> Live on AWS at <code>{LIVE}</code> while the deployment runs. Code: <code>{REPO}</code>. "
              "Demo sign-ins: <code>owner@indus.roados.demo</code>, <code>dispatcher@…</code>, <code>fleet@…</code>, "
              "<code>finance@…</code>, <code>driver1@…</code>, <code>admin@roados.demo</code> (password in the repository's seed data)."))

problem = chapter("02", "Context", "The problem and the solution", """
<div class="cols"><div><h3>The problem</h3><p>Road freight in Pakistan runs on phone calls and WhatsApp. Shippers cannot see where
a load is, carriers dispatch by memory, a breakdown on the motorway means hours of calls to find a mechanic, and invoices are
reconstructed from paper weeks later. Every handover loses information.</p></div>
<div><h3>The solution</h3><p>ATLAS puts the whole journey on one platform: a freight marketplace, dispatch with explained truck
recommendations, live GPS tracking with automatic alerts, a roadside assistance network, and invoicing on a double-entry
ledger. Every company sees only its own data; every change is recorded and published as an event.</p></div></div>
""" + img("products.jpg", "Three products on one shared platform.") + table(
    ["Product", "Main users", "Key capabilities"],
    [["FreightOS", "Shippers, carriers", "Freight requests, quotes and offers, 22-state shipments, documents, proof of delivery, extra charges, public tracking"],
     ["FleetOS", "Dispatchers, fleet managers, drivers", "Vehicles, drivers, licences, inspections, dispatch matching, assignment saga, live tracking, maintenance, fuel"],
     ["RoadAssist", "Drivers, dispatchers, providers", "Breakdown reports (offline-safe), priority rules, provider matching by distance, cost and ETA, repair / tow / replacement"],
     ["Platform", "Everyone", "Multi-tenancy, RBAC, billing and ledger, notifications, audit log, Kafka event bus, OSRM road routing"]]))

arch = chapter("03", "Architecture", "System architecture", img("system-architecture.jpg", "Request flow: clients, gateway, services and data stores.") + """
<h2>Design decisions</h2><ul>
<li><b>Modular monolith.</b> One deployable API with 16 strictly separated modules: simple to run and test, and any module can be split out later where load demands it.</li>
<li><b>Separate tracking service.</b> GPS ingestion is bursty and CPU-bound; it scales independently so it never slows the main API.</li>
<li><b>Transactional outbox.</b> Every state change and its event are written in one database transaction, then relayed to Kafka: no lost or phantom events.</li>
<li><b>Idempotent consumers and a dead-letter queue.</b> Each event is processed exactly once; failures retry with backoff, then go to a DLQ with an alert.</li>
<li><b>Honest labels.</b> Simulated GPS, simulated payments and approximate routes are always labelled in the interface and the API.</li></ul>
""" + table(["Layer", "Technology"], [["Front end", "React, TypeScript, MapLibre GL, installable PWA for drivers"],
    ["Back end", "Python 3.12, FastAPI, SQLAlchemy 2, Alembic"], ["Data", "PostgreSQL 16 + PostGIS, Redis 7, S3"],
    ["Events", "Kafka (Redpanda in staging, Amazon MSK in production)"], ["Routing", "OSRM on the OpenStreetMap road network of Pakistan"],
    ["Platform", "Docker, Kubernetes (EKS), Helm, Terraform, GitHub Actions, Prometheus, Grafana"]]))

design = chapter("04", "Design", "Inside the platform", img("modules.jpg", "16 domain modules and the rules every module follows.")
    + img("shipment-lifecycle.jpg", "The 22-state shipment lifecycle; illegal transitions are rejected and audited."))
design2 = chapter("04", "Design", "Events and live tracking", img("event-flow.jpg", "Outbox → Kafka → idempotent consumers, with a worked breakdown example.")
    + img("gps-pipeline.jpg", "From a phone's GPS fix to an alert on the dispatcher's map."))

def guide_page(title, items):
    return chapter("05", "Product guide", title, "".join(screen(*i) for i in items))

g1 = guide_page("Signing in and the dashboard", [
    ("login.jpg", "Sign in", "Every user signs in with e-mail and password; the role decides which screens appear. Sessions use short-lived tokens with rotating refresh tokens.",
     ["Enter your e-mail and password, then <b>Sign in</b>.", "<b>Create an account</b> registers a new company; <b>Forgot password?</b> sends a reset link."], "Sign-in page."),
    ("dashboard.jpg", "Carrier dashboard", "The owner's home page: fleet status, revenue, on-time rate, open incidents and a live feed of operational alerts.",
     ["Click an alert to jump to the trip or vehicle.", "<b>Open control tower</b> switches to the live map."], "Carrier dashboard with live figures and alerts.")])
g2 = guide_page("Control tower", [
    ("control-tower.jpg", "The live map", "Every truck on a map of Pakistan, refreshed every 5 seconds, with status filters, incidents and planned routes.",
     ["Filter by status or city; tick <b>Active trips only</b>.", "Coloured markers show in transit, available, breakdown and assigned trucks."], "Control tower with the fleet on the map."),
    ("control-tower-truck.jpg", "Truck detail", "Selecting a truck shows its trip, progress, driver, ETA and cargo, and draws the planned route on the real road network.",
     ["Click a truck in the list or on the map.", "The route label shows <b>Road network</b> (OSRM) or <b>Approximate</b> when routing is unavailable."], "A truck's planned route, progress and ETA.")])
g3 = guide_page("Dispatch and trips", [
    ("dispatch.jpg", "Dispatch", "Shipments waiting for a truck, open trip exceptions, and explained recommendations: why each truck fits, and why others do not.",
     ["Pick a shipment on the left, review <b>Recommended trucks</b>, choose a driver.", "<b>Assign &amp; notify driver</b> reserves truck and driver with database-level double-booking protection."], "Dispatch with recommendations."),
    ("trip-detail.jpg", "Trip detail", "Progress along the route, the GPS trail, exceptions raised by the detectors and the assignment history.",
     ["Acknowledge or resolve exceptions.", "<b>Simulate GPS</b> starts a clearly labelled simulated drive for demos."], "Trip detail.")])
g4 = guide_page("Shipments and the marketplace", [
    ("shipments.jpg", "Shipments", "All shipments across the 22 states, with search and filters.", ["Click a row to open the shipment."], "Shipment list."),
    ("shipment-detail.jpg", "Shipment detail", "Route map, timeline of every status change, documents, proof of delivery and extra charges.",
     ["Advance the status (role-checked).", "Upload documents; approve extra charges."], "Shipment detail with its timeline.")])
g5 = guide_page("Marketplace, fleet and drivers", [
    ("marketplace.jpg", "Freight marketplace", "Open loads from shippers matched to this carrier's fleet, with quotations.", ["Open a request and send a quotation."], "Freight marketplace."),
    ("fleet.jpg", "Fleet", "Every vehicle with capacity, utilisation, documents and live status.", ["Click a vehicle for compliance, inspections and history."], "Fleet list.")])
g6 = guide_page("Vehicles, drivers and maintenance", [
    ("vehicle-detail.jpg", "Vehicle detail", "Compliance expiry, inspections (a failed inspection blocks departure), status history and utilisation.", ["Record an inspection or change status."], "Vehicle detail."),
    ("maintenance.jpg", "Maintenance and fuel", "Rule-based alerts: services due or overdue, expiring documents, fuel anomalies, repeated breakdowns; work orders with parts and labour.",
     ["<b>Run alert rules</b>, then <b>Create work order</b> from an alert.", "<b>Record fuel</b> to feed the efficiency checks."], "Maintenance alerts.")])
g7 = guide_page("Roadside assistance", [
    ("incidents.jpg", "Incidents", "Breakdowns and emergencies, prioritised by configurable rules.", ["Open an incident to dispatch help."], "Roadside incidents."),
    ("roadside-incident.jpg", "Incident detail", "Triage, location, nearby providers ranked by distance, cost and ETA, approval limits and the job's lifecycle.",
     ["Assign a provider; follow repair, tow or replacement to resolution."], "Incident detail with ranked providers.")])
g8 = guide_page("Finance", [
    ("finance.jpg", "Finance", "Invoices raised automatically from completed shipments, settlements and a balanced double-entry ledger.",
     ["Record a payment (simulated, labelled) or open the ledger tab."], "Finance overview."),
    ("invoice.jpg", "Invoice", "Line items with tax and approved extras, balance and payment history.", ["Payments are idempotent; refunds post reversing entries."], "Invoice detail.")])
g9 = guide_page("Customers, drivers and settings", [
    ("customers.jpg", "Customers", "The carrier's customer list (CRM) used for direct bookings.", ["Add a customer, then book a shipment for them."], "Customers."),
    ("drivers.jpg", "Drivers", "Drivers with licence classes, expiry and availability windows.", ["Matching only proposes drivers licensed for the vehicle."], "Drivers."),
    ("settings.jpg", "Settings", "Company profile, users and roles, invitations and API keys for devices.", ["Invite a user with a role; create an integration key."], "Settings.")])

driver = chapter("06", "Mobile", "Driver app and public tracking", """<p>Drivers install ATLAS on their phone as a web app.
They accept jobs, update each stop, share location while a trip runs and report breakdowns, which queue offline and sync later.</p>"""
    + img("driver-app.jpg", "My jobs.", "phone") + img("driver-job.jpg", "Job steps.", "phone") + img("driver-report.jpg", "Report a breakdown.", "phone")
    + "<h2>Public tracking</h2><p>Recipients follow a delivery through a private link, without an account.</p>"
    + img("m_public_tracking.jpg", "Public tracking page."))

admin = chapter("07", "Operations", "Platform administration", img("admin-health.jpg", "System health: services, queues, consumers and the outbox.", "half")
    + img("admin-audit.jpg", "Append-only audit log of every change, with actor, IP and correlation ID.", "half")
    + img("admin-organizations.jpg", "Organisations on the platform.", "half") + img("admin-providers.jpg", "Roadside provider verification.", "half"))

aws = chapter("08", "Cloud", "AWS deployment", img("aws-architecture.jpg", "ATLAS on AWS, created by Terraform and deployed with Helm.") + table(
    ["AWS service", "Role in ATLAS", "Configuration (staging)"],
    [["Amazon EKS 1.36", "Runs every service", "Managed node group, 2 × m7i-flex.large, HPA, PDBs, network policies"],
     ["Amazon RDS", "PostgreSQL 16 + PostGIS", "db.t4g.micro, private subnets, encrypted, automated backups, TLS enforced"],
     ["Amazon ElastiCache", "Live positions, cache, rate limits", "Redis 7.1, encryption in transit and at rest"],
     ["Elastic Load Balancing", "Public entry point", "ALB created by the AWS Load Balancer Controller from the ingress"],
     ["Amazon ECR", "Container images", "Immutable tags per release, lifecycle policy"],
     ["Amazon S3", "Documents, proof of delivery", "Versioned, encrypted, public access blocked"],
     ["Secrets Manager + KMS", "Database, Redis and signing secrets", "Synced into the cluster; never in images or Git"],
     ["IAM (OIDC)", "Least-privilege access", "One role per workload (IRSA); GitHub deploys without stored keys"],
     ["Amazon VPC", "Network", "10.40.0.0/16, public and private subnets in 2 availability zones"],
     ["Amazon CloudWatch", "Logs and metrics", "EKS control-plane logs, RDS and EC2 metrics"]])
    + callout("<b>Real-account constraints.</b> The course AWS account allows only ap-southeast-2, Free Tier instance types and no MSK or "
              "Spot. Terraform settings were adapted (on-demand m7i-flex.large, 1-day RDS backups) and the production profile keeps MSK and Multi-AZ."))

def console(items):
    return "".join(img(n, c, "half") for n, c in items)

aws2 = chapter("09", "Cloud", "AWS Console walkthrough", console([
    ("aws_01_eks_a.jpg", "EKS cluster roados-staging: active, Kubernetes 1.36."), ("aws_02_nodes_a.jpg", "Worker nodes in the managed node group."),
    ("aws_03_workloads_a.jpg", "Workloads: 31 pods, all running."), ("aws_04_ec2_a.jpg", "EC2 instances behind the node group."),
    ("aws_05_alb_a.jpg", "Application Load Balancer, active and internet-facing."), ("aws_06_rds_a.jpg", "RDS PostgreSQL instance, available.")]))
aws3 = chapter("09", "Cloud", "AWS Console walkthrough (continued)", console([
    ("aws_06_rds_b.jpg", "RDS configuration: PostgreSQL 16.13, password masked."), ("aws_07_redis_a.jpg", "ElastiCache Redis with encryption."),
    ("aws_08_ecr_a.jpg", "ECR images tagged per release."), ("aws_09_s3_a.jpg", "S3 document bucket with versioning."),
    ("aws_11_vpc_a.jpg", "VPC subnets across two availability zones."), ("aws_12_iam_a.jpg", "Six IAM roles, one per workload.")]))

k8s = chapter("10", "Operations", "Kubernetes operations and monitoring", img("t_kubectl_1.jpg", "kubectl against the EKS cluster: nodes, pods, ingress and services.")
    + img("g2_gps_run2.jpg", "Grafana on the cluster: GPS pipeline metrics.", "half") + img("g2_overview_run2.jpg", "Grafana: platform overview.", "half")
    + "<p>Prometheus scrapes every backend process (including the GPS consumer's own metrics port); seven Grafana dashboards and "
      "alert rules ship with the Helm chart. Grafana is reachable only through a port-forward, never publicly.</p>")

perf = chapter("11", "Measured", "Performance on AWS: load test", """<p>A Kubernetes Job ran the project's load generator inside the
cluster (no internet latency): 42 virtual dispatchers polling the screens and 420 virtual trucks sending a GPS fix every 5 seconds,
for 4 minutes, twice.</p>""" + img("aws-load-test.jpg", "Results measured on EKS, before and after the fix.")
    + table(["Metric", "Run 1 · default pools", "Run 2 · connection budget"],
            [["Server errors", '<span class="bad">2.4 % (615 × HTTP 500)</span>', '<span class="good">0</span>'],
             ["Throughput", "103 req/s · 76 GPS fixes/s", '<span class="good">117 req/s · 80 GPS fixes/s</span>'],
             ["Control tower p95", "1,250 ms", '<span class="good">272 ms</span>'], ["Dashboard p95", "1,545 ms", '<span class="good">425 ms</span>'],
             ["GPS ingest p50 / p95", "55 / 933 ms", "25 / 717 ms"]]))
perf2 = chapter("11", "Measured", "What the load test found", img("t_load.jpg", "Autoscaler decisions and database errors, from the real logs of both runs.")
    + img("cw_01_rds_connections.jpg", "CloudWatch: RDS connections at the limit in run 1, released after the fix.", "half")
    + img("cw_03_ec2_cpu.jpg", "CloudWatch: EKS node CPU during both runs.", "half")
    + """<div class="cols"><div><h3>Cause</h3><p>The autoscaler scaled the API to 6 pods; every process kept a pool of up to 20
connections, but db.t4g.micro allows 79. New tracking pods also stayed Pending: the two nodes were out of CPU.</p></div>
<div><h3>Fix</h3><p>Per-component pool sizes and a Helm check that refuses to deploy if the worst case exceeds the database limit
(52 of 60 in staging, 425 of 600 in production). The OSRM build no longer reserves a vCPU.</p></div></div>"""
    + callout("<b>Still to do.</b> GPS p95 (717 ms) misses its 300 ms target: it is CPU-bound on two small nodes shared with the load "
              "generator. Next step: a cluster autoscaler or larger nodes, then re-measure."))

quality = chapter("12", "Quality", "Security, reliability and testing", table(["Area", "What is in place"], [
    ["Authentication", "Argon2 passwords, short-lived JWTs, rotating refresh tokens, cross-tab token refresh"],
    ["Authorisation", "Role-based permissions, tenant scoping on every query, owner protection"],
    ["Abuse protection", "Per-IP and per-credential rate limits, strict limits on credential endpoints, trusted proxy hops"],
    ["Web security", "CSP and security headers, hidden source maps, no API docs in production"],
    ["Data", "Encryption at rest and in transit, private subnets, secrets only in Secrets Manager"],
    ["Reliability", "Leader election, outbox relay, retries and DLQ, poison-message handling, retention jobs, statement timeouts"],
    ["Recovery", "Backup and restore scripts with a drill: every record matched after restore"]]) + tiles([
    ("69", "backend unit and integration tests"), ("10", "web tests"), ("6 + 5", "browser end-to-end tests and business scenarios"), ("3", "Helm profiles linted and schema-checked")])
    + "<p>A full technical review covered security, data integrity, scalability and operations; its findings were fixed and re-verified. "
      "CI on GitHub Actions runs linting, tests, a Kafka integration test, dependency and secret scanning, Helm and Terraform validation.</p>")

closing = chapter("13", "Wrap-up", "Cost, limitations and next steps", table(["Mode", "Approx. cost per day", "Notes"], [
    ["Running (staging)", "≈ USD 10", "EKS control plane, two on-demand nodes, ALB, RDS, Redis"],
    ["Paused", "≈ USD 3.5–4", "Nodes at 0, RDS stopped; EKS, ALB and Redis keep billing"],
    ["Destroyed", "0", "Recreated with one Terraform apply and a Helm install"]]) + """<h2>Limitations</h2><ul>
<li>HTTPS needs a domain or CloudFront in front of the load balancer; the staging address is HTTP only.</li>
<li>The production profile (Amazon MSK, Multi-AZ RDS, Redis failover) is designed and validated but was not deployed.</li>
<li>GPS ingest misses its latency target under load on two small nodes; payments and GPS devices are simulated.</li></ul>
<h2>Next steps</h2><ul><li>CloudFront with a certificate for HTTPS; a cluster autoscaler; re-run the load test.</li>
<li>Real payment gateway (JazzCash / Easypaisa), SMS and e-mail via a local provider and SES.</li>
<li>Penetration test and a full-scale load test before production.</li></ul>""" + callout(
    f"<b>Source code:</b> <code>{REPO}</code> · README with architecture diagrams, deployment guide, cost guide and runbooks."))

pages = [cover, toc, problem, arch, design, design2, g1, g2, g3, g4, g5, g6, g7, g8, g9, driver, admin, aws, aws2, aws3, k8s,
         perf, perf2, quality, closing]
body = ""
for i, pg in enumerate(pages):
    if i >= 1:
        pass
    body += pg
html = f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>ATLAS project report</title><style>{CSS}</style></head><body>{body}</body></html>"
src = OUT.with_suffix(".html")
src.write_text(html, encoding="utf-8")
js = f"""
const {{ createRequire }} = require('node:module');
const r = createRequire({str(Path('apps/web/package.json').resolve())!r});
const {{ chromium }} = r('@playwright/test');
(async () => {{ const b = await chromium.launch(); const p = await b.newPage();
  await p.goto({src.as_uri()!r}); await p.waitForTimeout(1500);
  await p.pdf({{ path: {str(OUT)!r}, format: 'A4', printBackground: true, displayHeaderFooter: true, headerTemplate: '<span></span>', footerTemplate: '<div style="width:100%;font-size:7.5pt;color:#9aa3b8;padding:0 14mm;display:flex;justify-content:space-between;font-family:Segoe UI"><span>ATLAS · Cloud Computing Project Report</span><span class="pageNumber"></span></div>', margin: {{ top: '12mm', bottom: '16mm', left: '12mm', right: '12mm' }} }});
  await b.close(); }})();
"""
subprocess.run(["node", "-e", js], check=True)
print(f"{OUT} ({len(pages)} pages planned, {fig_no} figures)")
