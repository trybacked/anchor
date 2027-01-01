# Guida ai dati e agli indicatori di stabilimento

Versione 3.2 del 15 settembre 2025. A cura di Controllo di Gestione e Sistemi Informativi.

## 1. A cosa serve questa guida

In Ferralba i numeri escono da un gestionale nato molti anni fa e ampliato a più riprese: prima gli ordini e l'anagrafica, poi la qualità, infine la raccolta dei fermi e delle spedizioni. Alcuni campi sono rimasti per compatibilità e non vanno più letti. Questa guida dice quale dato usare e come calcolare gli indicatori che presentiamo in riunione di direzione. Se un foglio di calcolo personale dà un risultato diverso, fa fede la definizione scritta qui, salvo comunicazioni successive che la aggiornino in modo esplicito.

Le richieste di nuovi report vanno aperte sul portale interno indicando chi li userà, con quale frequenza e per quale decisione. Non vengono prese in carico richieste arrivate a voce o per messaggio. Prima di chiedere un nuovo estratto, controllare che non esista già nella cartella condivisa del Controllo di Gestione.

## 2. Codici di uso corrente

**Stato degli ordini di produzione**: 10 pianificato; 30 rilasciato in officina; 50 in lavorazione; 70 produzione terminata, in attesa di chiusura amministrativa; 90 chiuso amministrativamente; 99 annullato. Un ordine si considera **terminato** quando è in stato 70 oppure 90.

**Tipo di ordine**: PR produzione di serie; RL rilavorazione; CP campionatura e prototipi.

**Date dell'ordine**: la data di fine (data_fine) è il giorno in cui la produzione è finita in reparto; la data di chiusura (data_chius) è il giorno in cui l'amministrazione ha consuntivato l'ordine, anche settimane dopo. Per tutte le analisi di produzione, qualità e scarto si usa la data di fine.

**Stato qualità del lotto**: OK liberato; DER accettato in deroga; BLK bloccato in attesa di decisione; SCA scartato.

**Controlli qualità**: fase PROC in process, fase FIN collaudo finale. Esito C conforme, NC non conforme, CD conforme con deroga.

**Stato degli articoli**: A attivo, S sospeso, O obsoleto. Quando si parla di "articoli attivi" si intende solo lo stato A.

**Tipo cliente**: EXT cliente esterno; IC società del gruppo (le nostre filiali commerciali); INT utenze interne e di prova usate dai Sistemi Informativi.

**Spedizioni**: causale VEN vendita, OMA omaggio o campione gratuito, CLA conto lavoro; stato E emesso, A annullato. Un DDT annullato resta in archivio per numerazione ma non conta in nessun indicatore.

**Importi**: il costo standard degli articoli e i prezzi dei fornitori sono in euro; il valore delle righe di spedizione è registrato in centesimi di euro.

## 3. Dati superati

- La quantità di scarto scritta sull'ordine di produzione (campo qta_sc) risale a prima del MES, è stata alimentata solo in parte e non va usata. Lo scarto si legge esclusivamente dal registro scarti, riga per riga, collegato all'ordine.
- Il campo fornitore sull'anagrafica articoli (cod_for_std) riporta il primo fornitore inserito alla creazione del codice e non viene aggiornato. Il **fornitore principale** in vigore è quello contrassegnato (flag S) nella tabella di collegamento articolo-fornitore, ed è uno solo per articolo.
- La classe ABC in anagrafica non viene ricalcolata da anni.

## 4. Attribuzione allo stabilimento

La produzione, gli scarti, i lotti, i controlli e i fermi appartengono allo stabilimento della **linea** sulla quale è stato eseguito l'ordine (o sulla quale si è verificato il fermo). Lo stabilimento di partenza indicato sul DDT è soltanto il magazzino da cui parte la merce: il magazzino di Lumezzane spedisce spesso materiale prodotto altrove, quindi non va usato per sapere dove un pezzo è stato fatto. Per risalire al produttore di un pezzo spedito si passa dal lotto all'ordine e dall'ordine alla linea.

## 5. Indicatori

### 5.1 Tasso di scarto

Percentuale calcolata come pezzi scartati diviso la somma di pezzi buoni e pezzi scartati. Si considerano soltanto gli ordini di tipo PR terminati, attribuiti al periodo secondo la data di fine. Dai pezzi scartati si escludono quelli con causale AVV (avviamento), che sono un costo di attrezzaggio previsto a preventivo e non un difetto di processo. I pezzi buoni sono quelli dichiarati sull'ordine. Il rapporto si fa sui totali del periodo, non come media delle percentuali dei singoli ordini.

Causali del registro scarti: AVV avviamento, DIM dimensionale, SUP difetto superficiale, MAT materiale, ALT altro.

### 5.2 Ore di fermo non pianificato

Sono non pianificati i fermi con causale GUA (guasto), MMA (mancanza materiale), AQU (attesa qualità), ENE (mancanza energia o aria compressa) e MOP (mancanza operatore). Sono pianificati, e quindi esclusi, PMP (manutenzione programmata), ATT (attrezzaggio e cambio formato) e PAU (pause e turni non coperti). Le microfermate, cioè le registrazioni di durata inferiore a 5 minuti, sono escluse dall'indicatore perché confluiscono nelle perdite di velocità. La durata è la differenza tra ora di fine e ora di inizio; il fermo si attribuisce al giorno in cui è iniziato.

### 5.3 Resa al primo passaggio

Percentuale dei lotti il cui **primo** collaudo finale ha avuto esito C, sul totale dei lotti sottoposti a collaudo finale. Contano solo i lotti di ordini di tipo PR. Un esito in deroga (CD) al primo collaudo non è un primo passaggio riuscito. I ricontrolli successivi non modificano il risultato del lotto. Il lotto si attribuisce al periodo in cui è stato eseguito il primo collaudo finale. I controlli in process non entrano nel calcolo.

### 5.4 Spedito netto

Valore in euro delle righe dei DDT non annullati, con causale VEN, intestati a clienti esterni (tipo EXT). Le vendite alle società del gruppo sono eliminate perché verrebbero contate due volte nel consolidato; le utenze di prova non sono vendite. Il periodo è determinato dalla data di spedizione.

### 5.5 Puntualità di consegna

Si misura per riga di spedizione, sulle righe già consegnate di DDT non annullati, con causale VEN, verso clienti esterni. Una riga è puntuale se la data di consegna non supera la **data confermata** di oltre 3 giorni di calendario. Le consegne anticipate sono puntuali. La data richiesta dal cliente non entra nell'indicatore. La riga si attribuisce al periodo della data confermata e il risultato è la percentuale di righe puntuali.

## 6. Calendario di pubblicazione

Il cruscotto mensile viene pubblicato entro il quinto giorno lavorativo del mese successivo. I dati di un mese restano provvisori fino alla pubblicazione; eventuali rettifiche successive sono annotate in calce al cruscotto con la data e il nome di chi le ha richieste. Le presentazioni per la direzione usano sempre il dato pubblicato, non estrazioni fatte al momento.
