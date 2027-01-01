CREATE TABLE stabilimenti (
    cod_stab      varchar(2) PRIMARY KEY,
    nome          text NOT NULL,
    comune        text NOT NULL,
    provincia     varchar(2) NOT NULL,
    anno_apertura integer
);

CREATE TABLE linee (
    id_linea     integer PRIMARY KEY,
    cod_linea    varchar(10) NOT NULL UNIQUE,
    cod_stab     varchar(2) NOT NULL REFERENCES stabilimenti,
    descr        text NOT NULL,
    tipo         varchar(3) NOT NULL,
    cap_ora_nom  integer,
    flg_attiva   char(1) NOT NULL DEFAULT 'S'
);

CREATE TABLE articoli (
    cod_art       varchar(12) PRIMARY KEY,
    descr         text NOT NULL,
    famiglia      varchar(3) NOT NULL,
    um            varchar(3) NOT NULL,
    peso_kg       numeric(8,3),
    costo_std     numeric(10,2),
    cod_for_std   varchar(8),
    cls_abc       char(1),
    stato         char(1) NOT NULL,
    data_creaz    date
);

CREATE TABLE fornitori (
    id_for      integer PRIMARY KEY,
    cod_for     varchar(8) NOT NULL UNIQUE,
    rag_soc     text NOT NULL,
    paese       varchar(2) NOT NULL,
    categoria   varchar(3) NOT NULL,
    stato_qual  char(1) NOT NULL,
    data_qual   date
);

CREATE TABLE art_forn (
    cod_art        varchar(12) NOT NULL REFERENCES articoli,
    id_for         integer NOT NULL REFERENCES fornitori,
    flg_princ      char(1) NOT NULL DEFAULT 'N',
    lead_time_gg   integer,
    prezzo_eur     numeric(10,2),
    data_agg       date,
    PRIMARY KEY (cod_art, id_for)
);

CREATE TABLE clienti (
    id_cli     integer PRIMARY KEY,
    cod_cli    varchar(8) NOT NULL UNIQUE,
    rag_soc    text NOT NULL,
    paese      varchar(2) NOT NULL,
    settore    text,
    tipo_cli   varchar(3) NOT NULL,
    data_ins   date
);

CREATE TABLE ordini_prod (
    id_odp      integer PRIMARY KEY,
    num_odp     varchar(14) NOT NULL UNIQUE,
    cod_art     varchar(12) NOT NULL REFERENCES articoli,
    id_linea    integer NOT NULL REFERENCES linee,
    tipo_odp    varchar(2) NOT NULL,
    stato       varchar(2) NOT NULL,
    qta_pian    integer NOT NULL,
    qta_buona   integer NOT NULL DEFAULT 0,
    qta_sc      integer,          -- pre-MES
    data_ins    date NOT NULL,
    data_inizio date,
    data_fine   date,
    data_chius  date
);

CREATE TABLE lotti (
    id_lotto   integer PRIMARY KEY,
    cod_lotto  varchar(14) NOT NULL UNIQUE,
    id_odp     integer NOT NULL REFERENCES ordini_prod,
    data_prod  date NOT NULL,
    qta        integer NOT NULL,
    stato_q    varchar(3) NOT NULL
);

CREATE TABLE controlli_qualita (
    id_cq       integer PRIMARY KEY,
    id_lotto    integer NOT NULL REFERENCES lotti,
    fase        varchar(4) NOT NULL,
    data_ora    timestamp NOT NULL,
    n_campione  integer NOT NULL,
    n_difetti   integer NOT NULL,
    esito       varchar(2) NOT NULL,
    matr_isp    varchar(6)
);

CREATE TABLE scarti (
    id_scarto  integer PRIMARY KEY,
    id_odp     integer NOT NULL REFERENCES ordini_prod,
    data_reg   date NOT NULL,
    causale    varchar(3) NOT NULL,
    qta        integer NOT NULL,
    note       text
);

CREATE TABLE fermi_macchina (
    id_fermo   integer PRIMARY KEY,
    id_linea   integer NOT NULL REFERENCES linee,
    id_odp     integer REFERENCES ordini_prod,
    ts_inizio  timestamp NOT NULL,
    ts_fine    timestamp,
    causale    varchar(3) NOT NULL,
    matr_op    varchar(6)
);

CREATE TABLE spedizioni (
    id_sped        integer PRIMARY KEY,
    num_ddt        varchar(14) NOT NULL UNIQUE,
    id_cli         integer NOT NULL REFERENCES clienti,
    cod_stab_part  varchar(2) NOT NULL REFERENCES stabilimenti,
    causale        varchar(3) NOT NULL,
    stato          char(1) NOT NULL,
    data_sped      date NOT NULL,
    data_consegna  date,
    vettore        text
);

CREATE TABLE spedizioni_righe (
    id_sped        integer NOT NULL REFERENCES spedizioni,
    n_riga         integer NOT NULL,
    id_lotto       integer NOT NULL REFERENCES lotti,
    qta            integer NOT NULL,
    val_riga_cent  bigint NOT NULL,
    data_rich      date,
    data_conf      date,
    PRIMARY KEY (id_sped, n_riga)
);
