# Screenshots

The screens of ATLAS, captured on 2026-12-19 and 2026-12-30. All companies, people and phone numbers are demo data, and truck positions
come from the GPS simulator. The AWS site is not always running (see [STATUS.md](STATUS.md)), so this page shows the
application without it.

## Signing in

Every role uses the same sign-in page and then sees only its own screens.

<p align="center"><img src="images/screens/login.jpg" alt="Sign in" width="800"></p>

## Trucking company

| | |
|---|---|
| **Dashboard**<br>Fleet, deliveries, alerts and money at a glance, worked out from live records.<br><img src="images/screens/dashboard.jpg" alt="Dashboard"> | **Control tower**<br>Trucks on the map, with the active trips listed beside it.<br><img src="images/screens/control-tower.jpg" alt="Control tower"> |
| **Control tower: one truck**<br>Position, driver, cargo, arrival estimate and alerts for the selected truck.<br><img src="images/screens/control-tower-truck.jpg" alt="Control tower: one truck"> | **Freight marketplace**<br>Open loads that match the company's trucks and service areas.<br><img src="images/screens/marketplace.jpg" alt="Freight marketplace"> |
| **Shipments**<br>Every shipment with its route, cargo, price and current status.<br><img src="images/screens/shipments.jpg" alt="Shipments"> | **Dispatch**<br>Booked loads waiting for a truck and driver, and trips that need attention.<br><img src="images/screens/dispatch.jpg" alt="Dispatch"> |
| **Trips**<br>Active trips with progress, arrival estimate and alerts.<br><img src="images/screens/trips.jpg" alt="Trips"> | **Fleet**<br>Vehicles with status, use, downtime and document validity.<br><img src="images/screens/fleet.jpg" alt="Fleet"> |
| **Drivers**<br>Licences, expiry dates, availability and app access.<br><img src="images/screens/drivers.jpg" alt="Drivers"> | **Maintenance and fuel**<br>Work orders, service schedules, alerts and fuel records.<br><img src="images/screens/maintenance.jpg" alt="Maintenance and fuel"> |
| **Roadside incidents**<br>Breakdowns ranked by severity, with the status of the help requested.<br><img src="images/screens/incidents.jpg" alt="Roadside incidents"> | **Customers**<br>Customer accounts, credit limits and payment terms.<br><img src="images/screens/customers.jpg" alt="Customers"> |
| **Finance**<br>Invoices, settlements and a balanced ledger. Payments are recorded or simulated.<br><img src="images/screens/finance.jpg" alt="Finance"> | **Settings**<br>Company details, team, service areas, rules, integrations and security.<br><img src="images/screens/settings.jpg" alt="Settings"> |

### Detail pages

| | |
|---|---|
| **One shipment**<br>Progress, map, timeline, price, and pickup and delivery details.<br><img src="images/screens/shipment-detail.jpg" alt="One shipment"> | **One trip**<br>Planned route, progress, open problems and why this truck was chosen.<br><img src="images/screens/trip-detail.jpg" alt="One trip"> |
| **One vehicle**<br>Specification, documents and their expiry dates.<br><img src="images/screens/vehicle-detail.jpg" alt="One vehicle"> | **One roadside incident**<br>How the priority was scored, and the nearby providers asked to help.<br><img src="images/screens/roadside-incident.jpg" alt="One roadside incident"> |
| **One invoice**<br>Lines, totals and payments. The Pay button is a simulation.<br><img src="images/screens/invoice.jpg" alt="One invoice"> | |

## Business customer

| | |
|---|---|
| **Dashboard**<br>Shipments, transport spend and how each carrier performs.<br><img src="images/screens/business-dashboard.jpg" alt="Dashboard"> | **Create shipment**<br>Route, time windows, cargo and the vehicle needed.<br><img src="images/screens/business-new-shipment.jpg" alt="Create shipment"> |
| **Freight requests**<br>Every request with its quotations and the lowest price.<br><img src="images/screens/business-quotations.jpg" alt="Freight requests"> | **Comparing quotations**<br>Carriers' prices side by side, with the accepted one marked.<br><img src="images/screens/business-quotation-detail.jpg" alt="Comparing quotations"> |
| **Invoices**<br>Invoices received from carriers and the amount owed.<br><img src="images/screens/business-invoices.jpg" alt="Invoices"> | |

## Roadside provider

| | |
|---|---|
| **Service dashboard**<br>Requests, jobs, response time and revenue.<br><img src="images/screens/provider-dashboard.jpg" alt="Service dashboard"> | **Jobs**<br>A completed repair with its location, quote and approved charges.<br><img src="images/screens/provider-jobs.jpg" alt="Jobs"> |
| **Profile and availability**<br>Coverage area, services and prices.<br><img src="images/screens/provider-profile.jpg" alt="Profile and availability"> | **Earnings**<br>Invoices sent to trucking companies.<br><img src="images/screens/provider-earnings.jpg" alt="Earnings"> |

## Platform administrator

| | |
|---|---|
| **Organisations**<br>Approve or suspend the companies on the platform.<br><img src="images/screens/admin-organizations.jpg" alt="Organisations"> | **Roadside service providers**<br>Coverage, services and verification of each provider.<br><img src="images/screens/admin-providers.jpg" alt="Roadside service providers"> |
| **Audit log**<br>A record of changes and sign-ins that can only be added to.<br><img src="images/screens/admin-audit.jpg" alt="Audit log"> | **System health**<br>Database, Redis, Kafka, background work and routing status.<br><img src="images/screens/admin-health.jpg" alt="System health"> |

## Driver app

Opens on the driver's phone in the browser and can be installed to the home screen.

| My jobs | Job steps | Report a breakdown |
|---|---|---|
| <img src="images/screens/driver-app.jpg" alt="My jobs" width="250"> | <img src="images/screens/driver-job.jpg" alt="Job steps" width="250"> | <img src="images/screens/driver-report.jpg" alt="Report a breakdown" width="250"> |
