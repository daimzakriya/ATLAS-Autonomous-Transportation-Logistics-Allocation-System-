# Product requirements — RoadOS

**Product:** RoadOS — Intelligent Freight, Fleet & Roadside Operations Platform. **Market:** Pakistan first
(PKR, Pakistani corridors and licence classes), architecture ready for other markets (currency field, configurable
thresholds, pluggable routing).

## Problem

Freight in Pakistan is coordinated through phone calls, messaging apps, spreadsheets and disconnected GPS trackers.
Shippers cannot compare carriers or see where their goods are; carriers double-book trucks and lose track of
documents and maintenance; breakdowns on long corridors (M-9/N-5/M-5) are handled ad hoc; billing is manual.

## Users and jobs

| User | Primary jobs in RoadOS |
|---|---|
| Business customer (shipper) | Request transport, compare quotations, book, track, confirm delivery, pay invoices, raise disputes, rate carriers |
| Trucking company owner | Run the company: fleet, drivers, service areas, quotations, customers and contracts, revenue/expenses |
| Fleet manager | Availability, inspections, documents, maintenance schedules and work orders, fuel efficiency |
| Dispatcher | Assign trucks/drivers safely, monitor trips on the control tower, respond to delays, deviations and breakdowns, reassign loads |
| Driver | Accept jobs, navigate, update milestones with large controls, inspections, report breakdowns, proof of delivery — works with poor connectivity |
| Roadside provider | Receive nearby jobs, accept with ETA and quote, update progress, submit charges, get paid |
| Recipient | Track a shipment from a link, confirm receipt, report problems — no account needed |
| Platform administrator | Verify organisations and providers, resolve disputes, monitor health and audit logs |

## Scope (release 1)

FreightOS (marketplace, bookings, shipment lifecycle, documents, POD, invoices), FleetOS (fleet, drivers, dispatch
with explainable matching, live tracking with simulation, routing, delay/deviation detection, maintenance, fuel) and
RoadAssist (incidents, prioritisation, provider matching, job lifecycle, approvals, settlements), on one shared
identity, tenancy, event and billing core.

**Non-goals for release 1:** real payment processing (payments are recorded or explicitly simulated), live traffic
data, native mobile apps, machine-learning predictions (all "intelligence" is transparent rules), real telematics
device integrations (the ingestion API is device-ready; demo data comes from the labelled simulator).

## Success measures

Time from freight request to booking; share of bookings with ≥2 quotations; on-time delivery rate; breakdown
response time (request → provider accepted / arrived); fleet utilisation; invoice days-to-pay; zero double-bookings
and zero cross-tenant access incidents.

## Principles

Real workflows over mock-ups; honest labelling of simulated data, routing estimates and simulated payments;
security and tenant isolation by default; every number on a dashboard traceable to records.
