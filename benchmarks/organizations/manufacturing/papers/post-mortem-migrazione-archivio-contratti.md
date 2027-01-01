# Post-mortem: migrazione dell'archivio contratti sul server di Schio

Periodo dell'attività: marzo-maggio 2025. Responsabile dell'attività: Sistemi Informativi, con l'Ufficio Amministrazione. Redatto da Davide Pirovano il 12 giugno 2025.

Che cosa è successo. Circa 4.100 contratti scansionati sono stati trasferiti dal vecchio NAS a un archivio documentale. Dopo il trasferimento 212 file avevano nomi con lettere accentate non leggibili, e nell'elenco comparivano caratteri sostituiti da punti interrogativi.

Causa. La procedura di rinominazione non gestiva le lettere accentate del vecchio sistema. Nessuno aveva eseguito una prova su un campione prima del trasferimento completo.

Impatto. Due contratti di fornitura di trattamenti non sono stati trovati per circa tre giorni, durante la verifica di una richiesta di rinnovo. Il rinnovo non ha subito ritardi perché il fornitore aveva copia del contratto.

Cosa ha funzionato. La copia di sicurezza era stata fatta prima dell'avvio, quindi nessun file è andato perso. Il controllo a campione ha individuato il problema prima della chiusura.

Azioni:

1. Script di ripristino dei nomi, eseguito sui 212 file e verificato a mano.
2. Controllo a campione del dieci per cento su ogni lotto di migrazione successivo.
3. Il vecchio NAS resta spento e non viene cancellato fino alla fine dell'anno.

Timeline. Il 4 marzo 2025 è iniziato il trasferimento dei primi lotti. Il 19 marzo il controllo di un operatore ha rilevato i primi nomi illeggibili. Il 21 marzo la procedura è stata sospesa per due settimane, durante le quali è stato scritto lo script di ripristino. La migrazione è stata completata il 30 maggio 2025.

Lezioni. La prova su campione va fatta su un lotto reale e non su file di prova. Le copie di sicurezza devono essere verificate con un ripristino parziale, non solo con l'esito dello script. Il controllo a campione va documentato nel registro della migrazione.

Ringraziamenti. Il lavoro di verifica manuale è stato svolto da due colleghi dell'Ufficio Amministrazione, che hanno controllato i nomi uno per uno.
