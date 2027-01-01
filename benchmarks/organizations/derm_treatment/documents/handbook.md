# Dermatology clinic: data handbook

## Glossary and data notes

- All string columns should be matched exactly unless specified otherwise
- `patients.first_name`, `patients.last_name`, `doctors.first_name`, `doctors.last_name` can be filtered with ILIKE '%<text>%'
- `drugs.drug_name`, `diagnoses.diag_name` should be matched case insensitively
- day30_* will be empty if treatment has yet to progress to day 30. same for day100.
- PASI75D30 (75% reduction in PASI score on day 30) = COUNT(CASE WHEN day30_pasi_score <= 0.25 * day0_pasi_score THEN 1 END) / COUNT(day0_pasi_score)
- Mean change in TEWL = AVG(day30_tewl) - AVG(day0_tewl)  
- Proportion with improved itch = COUNT(CASE WHEN day30_itch_vas < day0_itch_vas THEN 1 END) / COUNT(*)
- Mean percent change in hair growth = AVG((day30_hfg - day0_hfg) / day0_hfg * 100)

Additional outcomes documented:
- day0_pasi_score: Baseline PASI score before treatment 
- day0_tewl: Baseline TEWL before treatment
- day0_itch_vas: Baseline itch VAS before treatment 
- day0_hfg: Baseline hair growth factor before treatment

## Definitions and reporting instructions

- To identify doctors who have prescribed a certain drug type and their respective states, first join doctors with treatments on doc_id, then filter by the drug type.
- To find the average weight of patients treated with a specific drug, first join patients with treatments on patient_id, then filter by the drug name.
- To get adverse events reported for treatments involving certain drugs, first join treatments with adverse_events on treatment_id, then join with drugs on drug_id to filter on the specific drug(s).
- To find the number of patients who have been diagnosed with a specific type of psoriasis and treated with a biologic drug, first join patients with treatments on patient_id, then join with diagnoses on diag_id, filtering by diagnosis and drug type.
- NPI (new patients increase) = the increase in number of new patients compared to the previous year. New patients are defined as patients starting their first treatment and require joining the patients table with the earliest record of each patient from the treatment table on patient_id
- SDR = a doctor's rank within their specialty by number of distinct drugs prescribed. Doctors prescribing more drugs will have a higher rank
- Last 6 months = DATE_TRUNC('month', CURRENT_DATE) - INTERVAL '6 months' to DATE_TRUNC('month', CURRENT_DATE) - INTERVAL '1 day'. Always join treatments with patients before using the treatments table. If not mentioned, the patient name provided is the first name.
- PMPD = per month patient diagnoses. PMTC = per month treatment count. Truncate start_dt to month for aggregation.
- Biologic drugs have drug_type = 'biologic'. Truncate start_dt to month for aggregation.
- If events from 2 different tables from the same interval are to be joined, join on the respective truncated date fields eg `FROM t1 JOIN t2 ON DATE_TRUNC('<interval>', t1.date)=DATE_TRUNC('<interval>', t2.date).
- Patients with gmail or yahoo email addresses
- Doctors whose first name starts with 'J' or last name contains 'son', case-insensitive
- PIC = private insured patient count
- CAW = cohort average weight in kilograms
- DDD (defined daily dose) = total drug amount consumed during one treatment / total days of treatment (end - start date in days), where end date is not null
- D7D100PIR (day 7 to day 100 PASI improvement rate) = (avg PASI score on day 100 - avg PASI score on day 7) / avg PASI score on day 7 * 100. This should only include patients who have non-null PASI scores for both timepoints.
