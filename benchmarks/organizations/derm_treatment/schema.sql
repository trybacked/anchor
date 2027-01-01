-- doctor dimension table
CREATE TABLE doctors (
  doc_id SERIAL PRIMARY KEY,
  first_name VARCHAR(50),
  last_name VARCHAR(50),
  specialty TEXT, -- possible values: dermatology, immunology, general, oncology
  year_reg INT, -- year the doctor was registered and obtained license
  med_school_name VARCHAR(100),
  loc_city VARCHAR(50),
  loc_state CHAR(2),
  loc_zip VARCHAR(10),
  bd_cert_num VARCHAR(20) -- board certification number
);

-- patient dimension table
CREATE TABLE patients (
  patient_id SERIAL PRIMARY KEY,
  first_name VARCHAR(50),
  last_name VARCHAR(50),
  date_of_birth DATE,
  date_of_registration DATE,
  gender VARCHAR(10), -- Male, Female, Others
  email VARCHAR(100),
  phone VARCHAR(20),
  addr_street VARCHAR(100),
  addr_city VARCHAR(50),
  addr_state CHAR(2), 
  addr_zip VARCHAR(10),
  ins_type TEXT, -- possible values: private, medicare, medicaid, uninsured
  ins_policy_num VARCHAR(20),
  height_cm FLOAT,
  weight_kg FLOAT
);

-- drug dimension table  
CREATE TABLE drugs (
  drug_id SERIAL PRIMARY KEY,
  drug_name VARCHAR(100),
  manufacturer VARCHAR(100),
  drug_type TEXT, -- possible values: biologic, small molecule, topical
  moa TEXT, -- mechanism of action
  fda_appr_dt DATE,  -- FDA approval date. NULL if drug is still under trial.
  admin_route TEXT, -- possible values: oral, injection, topical 
  dos_amt DECIMAL(10,2),
  dos_unit VARCHAR(20),
  dos_freq_hrs INT,
  ndc VARCHAR(20) -- National Drug Code  
);

-- diagnosis dimension table
CREATE TABLE diagnoses (
  diag_id SERIAL PRIMARY KEY,  
  diag_code VARCHAR(10),
  diag_name VARCHAR(100),
  diag_desc TEXT
);

-- treatment fact table
CREATE TABLE treatments (
  treatment_id SERIAL PRIMARY KEY,
  patient_id INT REFERENCES patients(patient_id),
  doc_id INT REFERENCES doctors(doc_id), 
  drug_id INT REFERENCES drugs(drug_id),
  diag_id INT REFERENCES diagnoses(diag_id),
  start_dt DATE,
  end_dt DATE,  -- NULL if treatment is ongoing
  is_placebo BOOLEAN,
  tot_drug_amt DECIMAL(10,2),
  drug_unit TEXT -- possible values: mg, ml, g
);

-- outcome fact table  
CREATE TABLE outcomes (
  outcome_id SERIAL PRIMARY KEY,
  treatment_id INT REFERENCES treatments(treatment_id),
  assess_dt DATE,
  day7_lesion_cnt INT, -- lesion counts on day 7.
  day30_lesion_cnt INT,
  day100_lesion_cnt INT,
  day7_pasi_score DECIMAL(4,1), -- PASI score range 0-72
  day30_pasi_score DECIMAL(4,1),
  day100_pasi_score DECIMAL(4,1),
  day7_tewl DECIMAL(5,2), -- in g/m^2/h  
  day30_tewl DECIMAL(5,2),
  day100_tewl DECIMAL(5,2),  
  day7_itch_vas INT, -- visual analog scale 0-100
  day30_itch_vas INT,
  day100_itch_vas INT,
  day7_hfg DECIMAL(4,1), -- hair growth factor range 0-5  
  day30_hfg DECIMAL(4,1),
  day100_hfg DECIMAL(4,1)
);

CREATE TABLE adverse_events (
  id SERIAL PRIMARY KEY, -- 1 row per adverse event per treatment_id
  treatment_id INT REFERENCES treatments(treatment_id),
  reported_dt DATE,
  description TEXT
);

CREATE TABLE concomitant_meds (
  id SERIAL PRIMARY KEY, -- 1 row per med per treatment_id
  treatment_id INT REFERENCES treatments(treatment_id),
  med_name VARCHAR(100),
  start_dt TEXT, -- YYYY-MM-DD
  end_dt TEXT, -- YYYY-MM-DD NULL if still taking
  dose_amt DECIMAL(10,2),
  dose_unit TEXT, -- possible values: mg, ml, g
  freq_hrs INT
);

-- insert into dimension tables first

COMMENT ON COLUMN doctors.specialty IS 'possible values: dermatology, immunology, general';
COMMENT ON COLUMN doctors.year_reg IS 'year the doctor was registered and obtained license';
COMMENT ON COLUMN doctors.bd_cert_num IS 'board certification number';
COMMENT ON COLUMN patients.gender IS 'Male, Female, Others';
COMMENT ON COLUMN patients.ins_type IS 'Insurance type. Possible values: private, medicare, medicaid, uninsured';
COMMENT ON COLUMN patients.ins_policy_num IS 'Insurance policy number';
COMMENT ON COLUMN drugs.drug_type IS 'possible values: biologic, small molecule, topical';
COMMENT ON COLUMN drugs.moa IS 'mechanism of action';
COMMENT ON COLUMN drugs.fda_appr_dt IS 'FDA approval date. NULL if drug is still under trial.';
COMMENT ON COLUMN drugs.admin_route IS 'possible values: oral, injection, topical';
COMMENT ON COLUMN drugs.dos_amt IS 'recommended dosage amount';
COMMENT ON COLUMN drugs.dos_unit IS 'recommended dosage unit';
COMMENT ON COLUMN drugs.dos_freq_hrs IS 'recommended number of hours between dosages';
COMMENT ON COLUMN drugs.ndc IS 'National Drug Code';
COMMENT ON COLUMN treatments.end_dt IS 'NULL if treatment is ongoing';
COMMENT ON COLUMN treatments.drug_unit IS 'possible values: mg, ml, g';
COMMENT ON COLUMN outcomes.day7_lesion_cnt IS 'lesion counts on day 7.';
COMMENT ON COLUMN outcomes.day7_pasi_score IS 'PASI score range 0-72';
COMMENT ON COLUMN outcomes.day7_tewl IS 'in g/m^2/h';
COMMENT ON COLUMN outcomes.day7_itch_vas IS 'visual analog scale 0-100';
COMMENT ON COLUMN outcomes.day7_hfg IS 'hair growth factor range 0-5';
COMMENT ON COLUMN adverse_events.id IS '1 row per adverse event per treatment_id';
COMMENT ON COLUMN concomitant_meds.id IS '1 row per med per treatment_id';
COMMENT ON COLUMN concomitant_meds.start_dt IS 'YYYY-MM-DD';
COMMENT ON COLUMN concomitant_meds.end_dt IS 'YYYY-MM-DD NULL if still taking';
COMMENT ON COLUMN concomitant_meds.dose_unit IS 'possible values: mg, ml, g';
