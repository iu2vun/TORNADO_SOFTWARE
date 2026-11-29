# Tornado EMStudio

GUI per openEMS nello stile HP 9845C (tema standard Tornado dal 22/11/2026): schermo nero, 8 colori puri,
softkey F1-F8 in video inverso, effetto CRT (sfocatura 0,35 - alone 0,9 - scanline 0,0 - angoli 0,5).

## Avvio
```
.\setup_venv.bat nopause          # crea .venv e installa requirements.txt + wheel openEMS (C:\opt\openEMS)
.\.venv\Scripts\python.exe tools\check_env.py
.\.venv\Scripts\python.exe tools\smoke_openems.py     # prova reale: linea microstrip, S11/S21, .s2p
.\.venv\Scripts\python.exe main.py [progetto.emsp.json] [--no-crt]
```
Test (senza openEMS, con solutore finto): `.\.venv\Scripts\python.exe -m pytest -q tests`

## Flusso
Riga di comando + softkey. `AIUTO` e `AIUTO EDIT` elencano tutti i comandi.

| Fase | Comandi |
|---|---|
| Progetto | `NUOVO LINEA/STUB/PATCH/FILTRO/CHEBY/GUIDA/CAVITA/VUOTO`, `APRI`, `SALVA`, `INFO`, `CHECK`, `UNDO/REDO` |
| Geometria | `MAT BOX CIL SFERA RETT POLI PORTA DEL MUOVI COPIA SEL UNITA BC PAD ECCITA FREQ`, `IMPORTA "file.dxf|.gbr"` |
| Parametri | `PARAM nome valore`, espressioni ovunque (`BOX pec 0 0 0 w l/2 h`); costanti `pi c0 GHz mm ...` |
| Mesh | `CELLE`, `MESH`, `GRIGLIA` (regola 1/3-2/3 sui bordi dei metalli, lamine su linee esatte) |
| Simulazione | `RUN`, `STOP`, `STORICO`, `CARICA` (una simulazione per porta eccitata) |
| Risultati | `VISTA GEOM/SPAR/FF/CAMPO`, `TRACCE`, `DB`, `FASE`, `ESPORTA` (Touchstone) |
| Campo lontano | `FARFIELD f_GHz`, `FF` (3D a fili e tagli polari, direttivita', efficienza) |
| Campo vicino | `MONITOR nome E|H f_GHz x|y|z|VOL [pos]`, `CAMPO [nome] MAG|ANIM|FERMA` |
| Filtri combline | `COMB SINTESI/GEO/SET/MODELLO/CURVA/IRIS/PRESA/ACCORDA/TUNE/RIFINISCI/SALVA/CARICA/STATO` (vedi sotto) |
| Studi | `SWEEP`, `OTTIMIZZA` (Nelder-Mead con limiti), `APPLICA`; metriche `S11MAX S21MIN S11AT FRES BW ...`; tabella CSV |

## Filtri cavity combline (`COMB`)
Progetto di un filtro passabanda combline (metodo Swanson K&Q) con simulazione EM reale, in 3 fasi:
1. `COMB SINTESI f1 f2 [RL] [N]` e `COMB GEO [QU q] [MAT materiale] [SETTO mm]`: sintesi di Dishal (K e Qex) e dimensioni della cavita'.
2. `COMB MODELLO K` / `QEX` + `SWEEP` con metrica `COMBK` / `COMBQEX` + `COMB CURVA K|QEX`, `COMB ACCORDA`, `COMB IRIS`, `COMB PRESA`:
   curve K(iride) e Qex(altezza della presa) estratte dall'EM, quindi iridi e presa.
3. `COMB MODELLO FILTROT` + `RUN` (porte sul gap di ogni risonatore, eccitate solo quelle necessarie per simmetria e reciprocita'),
   `COMB TUNE` (port tuning: gap per risonatore) e `COMB RIFINISCI` (K e Qex reali del filtro tarato, iridi e presa corretti).
`COMB SALVA` / `COMB CARICA` conservano specifica, geometria e curve.

## Moduli (`emstudio/`)
`model` (progetto JSON, schema 1) - `expr` (espressioni sicure) - `mesh` - `generate` (script openEMS) -
`runner` (processo separato, avanzamento dall'energia) - `touchstone` - `templates` (microstrip, patch, guida WR,
cavita', filtro di partenza) - `synth` (Chebyshev a linee accoppiate, solver 2D) - `importers` (DXF, Gerber) -
`fields` (dump HDF5) - `sweep` - `edit` - `filtri/` (sintesi, circuito, geometria, estrazione, comandi) - `gui/`.

## Verifica su openEMS reale
Il flusso combline (K, Qex, filtro a 9 porte) e' stato eseguito su openEMS reale. Difetti noti: reciprocita' ingresso/gap non perfetta (corretta in `COMB TUNE` con proiezione unitaria), `CalcPort` su linea microstrip, S11 di un tratto WR90 diritto (circa -9 dB).
Non verificato: firma di `AddMSLPort`/`CalcPort`, `CreateNF2FFBox(directions, mirror)`, layout HDF5 dei dump di campo,
espressione regolare dell'avanzamento, arresto con `taskkill`. La prova con `smoke_openems.py` va fatta su Windows.

## Fuori ambito
Import STEP/KiCad nativo (usare l'export Gerber/DXF), connettori coassiali, EMC e camera anecoica (vedi lo strumento sVSWR).
