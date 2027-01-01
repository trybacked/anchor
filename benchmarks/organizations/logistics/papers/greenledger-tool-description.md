# Greenledger: emissions estimate tool

Tool description for colleagues in Commercial and Business Intelligence. Written by IT with Business Intelligence, 5 March 2026.

## What it is

Greenledger is a hosted tool that estimates the CO2 for a customer's shipments from distance, vehicle type and load factor. Sales uses it to build the emissions statement that customers ask for. It is not an official measure. The figures are estimates in kilograms per shipment, and each statement says so.

## Data it reads

Greenledger reads a weekly export from the reporting database. The export is placed in an encrypted folder at 06:00 on Mondays. It holds shipment identifiers, origin and destination postcodes, the service code and the vehicle class of the run. No customer names are exported. Shipments are exported by booking date, so a shipment booked late in one week appears in the next export.

## Licences and access

The company holds twenty named licences. Access is requested through IT, and a licence that has not been used for 60 days is withdrawn. Greybacks are shown in the export with the vehicle class set to unknown, because we do not hold the vehicle data for subcontracted runs.

## Known limits

- Subcontracted runs show the vehicle class as unknown, and Greenledger then applies a default factor of 0.9 kg of CO2 per kilometre.
- The load factor is estimated from the parcel count, not measured on the vehicle.
- Results for one month are not comparable with results for another month if the method version has changed in between.

## Tips

Quote the method version in every statement. Method version 2.1 is current, and results from version 1.x must not be compared with it. When you send a statement, name the tool, so that a customer who asks about the method can be sent the method note.
