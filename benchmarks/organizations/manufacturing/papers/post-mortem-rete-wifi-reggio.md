# Post-mortem: interruzione della rete Wi-Fi a Reggio Emilia, 14 settembre 2025

Redatto da Davide Serra, referente dei Sistemi Informativi per Reggio Emilia, il 22 settembre 2025. Partecipanti alla revisione: due tecnici di rete, il capoturno del turno di sera e un rappresentante della manutenzione.

## Che cosa è successo

Il 14 settembre alle 19.10 un access point nel corridoio C si è spento, seguito da altri due nell'area uffici. Le tabelle di produzione del turno di sera sono rimaste bloccate sui terminali di linea per tre ore e quaranta minuti. Le rilevazioni sono state fatte a mano su fogli di emergenza, poi riportate a sistema il giorno dopo.

## Causa

Il 12 settembre erano state installate due telecamere nuove sul corridoio C, alimentate dallo stesso switch degli access point. Lo switch fornisce corrente ai dispositivi attraverso il cavo di rete e, con le telecamere attive, il limite del nodo è stato superato. L'alimentatore è andato in protezione e ha spento i dispositivi a valle.

## Azioni

Lo switch è stato spostato su un secondo armadio di rete. Le telecamere hanno ora un'alimentazione propria. È stato aggiunto un controllo mensile del carico dello switch, registrato nel ticket della rete. La durata dell'interruzione è stata portata in riunione come caso di studio.

## Che cosa non ha funzionato

Il cambio delle telecamere non ha avuto una verifica di carico. Il ticket di installazione è stato chiuso prima del collaudo. La segnalazione dell'interruzione è arrivata al centralino dopo mezz'ora perché il numero della linea di produzione non era aggiornato sulla lista dei reperibili.

## Prossimi passi

Davide Serra aggiorna la lista dei reperibili entro il 30 settembre. Il tecnico di rete che chiude un ticket di installazione allega la misura di carico. I turni di sera ricevono una copia della procedura per la compilazione dei fogli di emergenza.
