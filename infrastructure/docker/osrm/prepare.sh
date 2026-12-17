#!/bin/sh
# Builds an OSRM car routing graph (MLD) from the Pakistan OpenStreetMap extract downloaded by the
# osrm-download service. Runs once; later starts reuse the prepared files in the osrmdata volume.
set -e
cd /data
if [ -f pakistan-latest.osrm.mldgr ]; then echo "OSRM data already prepared"; exit 0; fi
[ -s pakistan-latest.osm.pbf ] || { echo "pakistan-latest.osm.pbf missing (osrm-download failed?)"; exit 1; }
osrm-extract -p /opt/car.lua pakistan-latest.osm.pbf
osrm-partition pakistan-latest.osrm
osrm-customize pakistan-latest.osrm
echo "OSRM data ready"
