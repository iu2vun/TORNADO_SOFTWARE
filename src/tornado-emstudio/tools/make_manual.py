"""Genera docs/Manuale_TornadoEMStudio.pdf (reportlab). Prima: python tools/make_screenshots.py"""
import os, sys
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.lib.enums import TA_LEFT
from reportlab.platypus import (BaseDocTemplate, PageTemplate, Frame, Paragraph, Spacer, Image, Table, TableStyle,
                                PageBreak, KeepTogether, ListFlowable, ListItem, NextPageTemplate)
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG = os.path.join(ROOT, "docs", "img")
OUT = os.path.join(ROOT, "docs", "Manuale_TornadoEMStudio.pdf")
sys.path.insert(0, ROOT)
try:
    from emstudio import __version__ as APP_VERSION
except Exception:
    APP_VERSION = "0.2.0"

ORANGE = colors.HexColor("#ff8a1f"); DARK = colors.HexColor("#121417"); GREY = colors.HexColor("#5a6068")
LIGHT = colors.HexColor("#f3f4f6"); LINE = colors.HexColor("#d5d8dd")

FONT, FONTB, MONO = "Helvetica", "Helvetica-Bold", "Courier"
for reg, bold in (("DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),):
    for d in ("/usr/share/fonts/truetype/dejavu", "C:/Windows/Fonts"):
        if os.path.exists(os.path.join(d, reg)):
            pdfmetrics.registerFont(TTFont("DV", os.path.join(d, reg)))
            pdfmetrics.registerFont(TTFont("DVB", os.path.join(d, bold)))
            FONT, FONTB = "DV", "DVB"
mono_path = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
if os.path.exists(mono_path):
    pdfmetrics.registerFont(TTFont("DVM", mono_path)); MONO = "DVM"

S = {
    "body": ParagraphStyle("body", fontName=FONT, fontSize=9.6, leading=13.6, textColor=colors.HexColor("#1c1f24"), spaceAfter=5),
    "h1": ParagraphStyle("h1", fontName=FONTB, fontSize=18, leading=22, textColor=DARK, spaceBefore=4, spaceAfter=8),
    "h2": ParagraphStyle("h2", fontName=FONTB, fontSize=12.2, leading=16, textColor=ORANGE, spaceBefore=10, spaceAfter=4),
    "cap": ParagraphStyle("cap", fontName=FONT, fontSize=8, leading=10.5, textColor=GREY, spaceAfter=8),
    "code": ParagraphStyle("code", fontName=MONO, fontSize=8.4, leading=11.2, backColor=LIGHT, borderPadding=(4, 5, 4, 5),
                           textColor=DARK, spaceBefore=3, spaceAfter=8, leftIndent=4, rightIndent=4),
    "note": ParagraphStyle("note", fontName=FONT, fontSize=9, leading=12.6, backColor=colors.HexColor("#fff4e6"),
                           borderColor=ORANGE, borderWidth=0.6, borderPadding=(5, 6, 5, 6), spaceBefore=4, spaceAfter=9,
                           textColor=colors.HexColor("#5a3300")),
    "cell": ParagraphStyle("cell", fontName=FONT, fontSize=8.7, leading=11.4),
    "cellb": ParagraphStyle("cellb", fontName=FONTB, fontSize=8.7, leading=11.4, textColor=colors.white),
    "toc": ParagraphStyle("toc", fontName=FONT, fontSize=10.4, leading=17, textColor=DARK),
}
P = lambda t, s="body": Paragraph(t, S[s])
def H1(t): return P(t, "h1")
def H2(t): return P(t, "h2")
def NOTE(t): return P("<b>Nota.</b> " + t, "note")
def CODE(t): return Paragraph(t.replace(" ", "&nbsp;").replace("\n", "<br/>"), S["code"])
def BUL(items): return ListFlowable([ListItem(P(i), leftIndent=12, bulletColor=ORANGE) for i in items], bulletType="bullet",
                                    start="•", leftIndent=12, bulletFontSize=9)
def TAB(rows, widths, head=True):
    data = [[Paragraph(c, S["cellb"] if (head and r == 0) else S["cell"]) for c in row] for r, row in enumerate(rows)]
    t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1 if head else 0)
    st = [("GRID", (0, 0), (-1, -1), 0.4, LINE), ("VALIGN", (0, 0), (-1, -1), "TOP"),
          ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
          ("ROWBACKGROUNDS", (0, 1 if head else 0), (-1, -1), [colors.white, LIGHT])]
    if head: st += [("BACKGROUND", (0, 0), (-1, 0), DARK)]
    t.setStyle(TableStyle(st)); return t
def FIG(name, caption, w=172):
    from PIL import Image as PI
    im = PI.open(os.path.join(IMG, name + ".png")); r = im.height / im.width
    return KeepTogether([Image(os.path.join(IMG, name + ".png"), width=w * mm, height=w * mm * r),
                         P(caption, "cap")])

def page_deco(c, d):
    c.saveState()
    c.setFillColor(DARK); c.rect(0, A4[1] - 11 * mm, A4[0], 11 * mm, stroke=0, fill=1)
    c.setFillColor(ORANGE); c.rect(0, A4[1] - 11 * mm, 24 * mm, 11 * mm, stroke=0, fill=1)
    c.setFont(FONTB, 8.5); c.setFillColor(DARK); c.drawString(6 * mm, A4[1] - 7.2 * mm, "TORNADO")
    c.setFillColor(colors.white); c.setFont(FONT, 8.5)
    c.drawString(28 * mm, A4[1] - 7.2 * mm, f"Tornado EMStudio - Manuale d'uso - v{APP_VERSION}")
    c.setFillColor(GREY); c.setFont(FONT, 8)
    c.drawString(18 * mm, 10 * mm, "Tornado Laboratori")
    c.drawRightString(A4[0] - 18 * mm, 10 * mm, f"pag. {d.page}")
    c.restoreState()

def cover(c, d):
    c.saveState()
    c.setFillColor(DARK); c.rect(0, 0, A4[0], A4[1], stroke=0, fill=1)
    c.setFillColor(ORANGE); c.rect(0, A4[1] * 0.46, A4[0], 3, stroke=0, fill=1)
    # fulmine stilizzato
    p = c.beginPath(); x0, y0 = 38 * mm, A4[1] * 0.62
    pts = [(0, 40), (22, 40), (12, 0), (46, 52), (24, 52), (34, 92)]
    p.moveTo(x0 + pts[0][0] * mm * .8, y0 + pts[0][1] * mm * .8)
    for x, y in pts[1:]: p.lineTo(x0 + x * mm * .8, y0 + y * mm * .8)
    p.close(); c.setFillColor(ORANGE); c.drawPath(p, stroke=0, fill=1)
    c.setFillColor(colors.white); c.setFont(FONTB, 34); c.drawString(38 * mm, A4[1] * 0.38, "Tornado EMStudio")
    c.setFont(FONT, 14); c.setFillColor(ORANGE); c.drawString(38 * mm, A4[1] * 0.38 - 11 * mm, "Manuale d'uso")
    c.setFillColor(colors.HexColor("#c8ccd2")); c.setFont(FONT, 10.5)
    c.drawString(38 * mm, A4[1] * 0.38 - 24 * mm, "Interfaccia grafica per il simulatore elettromagnetico openEMS")
    c.drawString(38 * mm, A4[1] * 0.38 - 31 * mm, f"Versione {APP_VERSION}  -  Tornado Laboratori")
    c.restoreState()

doc = BaseDocTemplate(OUT, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=20 * mm, bottomMargin=17 * mm,
                      title="Tornado EMStudio - Manuale d'uso", author="Tornado Laboratori")
fr = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")
doc.addPageTemplates([PageTemplate(id="cover", frames=[fr], onPage=cover), PageTemplate(id="body", frames=[fr], onPage=page_deco)])


E = [NextPageTemplate("body"), PageBreak()]

E += [H1("Indice"), P(
    "1. Che cos'e' Tornado EMStudio<br/>2. Installazione<br/>3. Interfaccia: riga di comando e softkey<br/>"
    "4. Progetto e geometria<br/>5. Mesh e simulazione<br/>6. Risultati: parametri S<br/>"
    "7. Campo vicino e campo lontano<br/>8. Studi: sweep e ottimizzazione<br/>"
    "9. Risoluzione dei problemi<br/>10. Riferimenti rapidi", "toc"), PageBreak()]

# ------------------------------------------------------------------ 1
E += [H1("1. Che cos'e' Tornado EMStudio"),
      P("Tornado EMStudio e' un'interfaccia grafica per <b>openEMS</b>, il simulatore elettromagnetico FDTD. Serve a descrivere una struttura "
        "(linee microstrip, stub, antenne patch, filtri a linee accoppiate, guide d'onda, cavita'), a generare la mesh, a lanciare la "
        "simulazione e a leggere i risultati: parametri S, campo vicino e diagramma di irradiazione."),
      BUL(["<b>Riga di comando e softkey</b>: ogni operazione e' un comando (<b>AIUTO</b> li elenca) e ha il suo tasto funzione F1-F8.",
           "<b>Modelli di partenza</b>: linea, stub, patch, filtro, filtro Chebyshev sintetizzato, guida WR, cavita'.",
           "<b>Parametri ed espressioni</b> ovunque (<b>PARAM</b>), per usare le quote come variabili.",
           "<b>Importazione</b> di geometria 2D da DXF e Gerber, come lamine metalliche.",
           "<b>Risultati</b>: S-parametri con esportazione Touchstone, campo vicino (mappa e animazione), campo lontano.",
           "<b>Studi</b>: sweep di un parametro e ottimizzazione (Nelder-Mead) su metriche come S11 massimo, frequenza di risonanza, banda."]),
      NOTE("Gli screenshot di questo manuale sono stati ottenuti senza il solutore: le curve S e il campo mostrati sono <b>dati di prova</b> "
           "(un filtro passa-banda sintetico e un campo di esempio), servono solo a far vedere l'interfaccia. "
           "Alcune funzioni dipendono dall'interfaccia Python di openEMS e non sono ancora state provate su una simulazione reale: "
           "firma di AddMSLPort/CalcPort, CreateNF2FFBox, formato dei dump di campo, lettura dell'avanzamento, arresto con taskkill."),
      FIG("01_geometria", "Figura 1 - Finestra principale: vista 3D, registro dei comandi, riga di comando e softkey.")]

# ------------------------------------------------------------------ 2
E += [H1("2. Installazione"),
      P("Il programma funziona su Windows 10/11 a 64 bit. L'installer <b>TornadoEMStudio-Setup-x.y.z.exe</b> contiene tutto, <b>compreso openEMS</b> "
        "(cartella <i>openEMS</i> accanto all'eseguibile): non serve installare altro. Le licenze dei componenti inclusi sono nel file "
        "<i>THIRD_PARTY.txt</i>."),
      TAB([["Componente", "A che serve", "Come si ottiene"],
           ["<b>openEMS 0.37</b> (con CSXCAD)", "Solutore FDTD e interfaccia Python.", "Incluso nell'installer."],
           ["Inno Setup 6", "Solo per chi crea l'installer dai sorgenti.", "Automatico con <b>installa_dipendenze.bat</b>."]],
          [48, 70, 56]),
      Spacer(1, 4),
      H2("2.1 Dove vengono salvate le simulazioni"),
      P("Ogni simulazione crea una cartella <b>AAAAMMGG_HHMMSS_nnn</b> con il progetto, lo script generato, i dati di openEMS e il registro. "
        "Con il programma installato stanno in <b>%APPDATA%\\TornadoEMStudio\\runs\\&lt;progetto&gt;</b>; quando si lancia dai sorgenti, nella cartella <i>runs</i> del progetto. "
        "<b>STORICO</b> le elenca e <b>CARICA</b> riapre i risultati di una di esse."),
      H2("2.2 Dai sorgenti"),
      P("<b>setup_venv.bat</b> crea il venv (Python 3.13), installa i pacchetti di <i>requirements.txt</i> e collega le wheel di openEMS da "
        "<b>C:\\opt\\openEMS</b> (altra cartella con la variabile <b>OPENEMS_PATH</b>). Poi:"),
      CODE(".venv\\Scripts\\python.exe tools\\check_env.py\n.venv\\Scripts\\python.exe tools\\smoke_openems.py\n.venv\\Scripts\\python.exe main.py [progetto.emsp.json] [--no-crt] [--no-splash]"),
      P("<b>smoke_openems.py</b> e' la prova reale: simula una linea microstrip e produce S11/S21 e un file .s2p."),
      H2("2.3 Creare l'installer"),
      P("<b>build.bat</b> crea cartella e installer; <b>build.bat onefile</b> il file unico; <b>build.bat skipdeps</b> salta il controllo delle dipendenze di sistema. "
        "Serve openEMS in C:\\opt\\openEMS (o OPENEMS_PATH): build.bat ne copia i file nella cartella del programma e installa le wheel nel venv.")]

# ------------------------------------------------------------------ 3
E += [H1("3. Interfaccia: riga di comando e softkey"),
      P("In alto la riga con progetto e stato; sotto la vista (3D, S-parametri, diagramma, campo); poi il registro dei comandi, la riga di comando "
        "e, in basso, otto <b>softkey</b> F1-F8 in video inverso. Lo schermo e' nero con otto colori puri e l'effetto CRT del tema HP 9845C "
        "(si disattiva con <b>--no-crt</b>); <b>--no-splash</b> salta la schermata di avvio. <b>F11</b> = schermo intero."),
      TAB([["Menu softkey", "Tasti"],
           ["<b>PROGETTO</b>", "NUOVO LINEA, STUB, PATCH, FILTRO, VUOTO; APRI; SALVA"],
           ["<b>GEOMETRIA</b>", "ELENCO, CONTROLLA, SEL +/-, ELIMINA, UNDO, REDO"],
           ["<b>MESH</b>", "CALCOLA, MOSTRA MESH, PIU' FINE, PIU' GROSSA"],
           ["<b>SIMULA</b>", "AVVIA, STOP, STORICO, APPLICA MIGLIORE"],
           ["<b>RISULTATI</b>", "S11, S21, S12, S22, DB, FASE, ESPORTA TOUCHSTONE"],
           ["<b>VISTA</b>", "GEOM 3D, S-PAR, DIAGR. IRRAD., RIPRISTINA, MESH ON/OFF, FF 3D, FF POLARE"],
           ["<b>AIUTO</b>, <b>ESCI</b>", "Elenco dei comandi; chiude il programma."]],
          [40, 134]),
      Spacer(1, 4),
      P("I comandi si scrivono nella riga in basso, maiuscole o minuscole; i nomi con spazi vanno tra virgolette. <b>AIUTO EDIT</b> mostra la sintassi dei comandi di modifica. "
        "Gli errori compaiono nel registro e non interrompono il programma.")]

# ------------------------------------------------------------------ 4
E += [H1("4. Progetto e geometria"),
      P("Un progetto e' un file <b>.emsp.json</b> (<b>APRI</b>, <b>SALVA</b>). Si parte da un modello o da un progetto vuoto (<b>NUOVO VUOTO</b>):"),
      TAB([["Comando", "Modello"],
           ["NUOVO LINEA [lung z0 er h]", "Linea microstrip (mm)."],
           ["NUOVO STUB [lung stub z0 er h]", "Linea con stub aperto."],
           ["NUOVO PATCH [f_GHz er h]", "Antenna patch con alimentazione a inserto, con campo lontano."],
           ["NUOVO FILTRO [f_GHz n er h]", "Filtro a linee accoppiate (geometria di partenza)."],
           ["NUOVO CHEBY [f_GHz FBW n ripple_dB er h]", "Filtro a linee accoppiate sintetizzato (Chebyshev, solver 2D quasi-statico)."],
           ["NUOVO GUIDA [WR90 lung iride]", "Tratto di guida rettangolare, modo TE10, iride opzionale."],
           ["NUOVO CAVITA [a b d sonda]", "Cavita' rettangolare PEC con sonda; le risonanze analitiche sono nelle note."]],
          [70, 104]),
      Spacer(1, 4),
      FIG("02_patch", "Figura 2 - Antenna patch: conduttori in giallo, porta in rosso, dielettrico in azzurro."),
      H2("4.1 Modifica"),
      P("Primitive e proprieta': <b>MAT BOX CIL SFERA RETT POLI PORTA DEL MUOVI COPIA BC PAD ECCITA UNITA NOME</b>; selezione con <b>SEL n|+|-|0</b>, "
        "<b>UNDO</b>/<b>REDO</b>. <b>INFO</b> riassume il progetto, <b>CHECK</b> lo verifica. Le quote accettano espressioni e costanti "
        "(<i>pi, c0, GHz, mm</i>...). Con <b>PARAM nome valore</b> si definisce un parametro: "
        "<i>BOX pec 0 0 0 w 2*w h</i>."),
      H2("4.2 Importazione"),
      P("<b>IMPORTA \"file\" [materiale] [quota]</b> legge DXF e Gerber RS-274X e crea lamine alla quota indicata. Non e' prevista l'importazione STEP/KiCad nativa: "
        "si usa l'esportazione Gerber o DXF.")]

# ------------------------------------------------------------------ 5
E += [H1("5. Mesh e simulazione"),
      P("<b>FREQ f1 f2 [punti]</b> imposta la banda (GHz); <b>CELLE n</b> le celle per lunghezza d'onda. <b>MESH</b> calcola la griglia "
        "(regola 1/3-2/3 sui bordi dei metalli, lamine su linee esatte) e scrive nel registro dimensioni, numero di celle e passo temporale. "
        "<b>GRIGLIA</b> la mostra nella vista 3D."),
      P("<b>RUN</b> mette in coda la simulazione: una per ogni porta eccitata, in un processo separato, con avanzamento stimato dal calo di energia. "
        "<b>STOP</b> la ferma, <b>STORICO</b> elenca i run, <b>CARICA n</b> riapre i risultati."),
      NOTE("La durata dipende dalla struttura e dalla mesh: cella piu' fine = molto piu' tempo. Il progresso mostrato e' una stima.")]

# ------------------------------------------------------------------ 6
E += [H1("6. Risultati: parametri S"),
      P("<b>VISTA SPAR</b> mostra i parametri S; <b>TRACCE S11 S21</b> sceglie le tracce, <b>DB</b> e <b>FASE</b> la grandezza. "
        "<b>ESPORTA [file.sNp]</b> scrive il file Touchstone. Con il solutore reale il file si ottiene dopo il RUN; "
        "<b>CARICA</b> riporta i risultati di un run precedente."),
      FIG("03_parametri_s", "Figura 3 - Parametri S (nell'immagine: dati di prova, non una simulazione).")]

# ------------------------------------------------------------------ 7
E += [H1("7. Campo vicino e campo lontano"),
      TAB([["Comando", "Funzione"],
           ["MONITOR nome E|H f_GHz x|y|z|VOL [pos]", "Definisce un dump di campo (eccitando la porta 1). <b>MONITOR DEL nome</b> lo toglie."],
           ["CAMPO [nome] [MAG|ANIM|FERMA] [COMP x|y|z|AUTO] [TAGLIO x|y|z pos] [FASE gradi]", "Mostra il campo (<b>VISTA CAMPO</b>): modulo, animazione di fase, componente, piano di taglio."],
           ["FARFIELD f_GHz | OFF", "Attiva il campo lontano."],
           ["FF [3D|POLARE|n|PHI gradi]", "Diagramma di irradiazione: 3D a fili o tagli polari, direttivita' ed efficienza."]],
          [78, 96]),
      Spacer(1, 4),
      FIG("04_campo", "Figura 4 - Mappa del campo E (nell'immagine: campo di esempio, non una simulazione).")]

# ------------------------------------------------------------------ 8
E += [H1("8. Studi: sweep e ottimizzazione"),
      P("<b>SWEEP nome v1 v2 n ... METRICA</b> scorre i valori di un parametro (una simulazione per punto). "
        "<b>OTTIMIZZA nome lo hi ... METRICA [EVAL n]</b> cerca il minimo con Nelder-Mead entro i limiti; <b>APPLICA</b> assegna il valore migliore; <b>STOP</b> ferma lo studio. "
        "I risultati dello sweep si salvano in una tabella CSV."),
      TAB([["Metrica", "Significato"],
           ["S11MAX f1 f2 | S11MIN f1 f2", "Massimo / minimo di S11 nella banda."],
           ["S21MIN f1 f2 | S21MAX f1 f2", "Minimo / massimo di S21 nella banda."],
           ["S11AT f | S21AT f", "Valore alla frequenza f."],
           ["FRES [f1 f2]", "Frequenza di risonanza."],
           ["BW", "Banda."]],
          [64, 110]),
      Spacer(1, 4),
      P("Ogni metrica e' seguita da <b>MIN</b>, <b>MAX</b> o <b>TARGET valore</b>.")]

# ------------------------------------------------------------------ 9
E += [H1("9. Risoluzione dei problemi"),
      TAB([["Sintomo", "Causa probabile", "Rimedio"],
           ["Il RUN non parte o l'errore cita CSXCAD/openEMS", "openEMS non trovato.",
            "Installato: reinstallare il programma (la cartella <i>openEMS</i> accanto all'exe deve esistere). Dai sorgenti: controllare <b>C:\\opt\\openEMS</b> o OPENEMS_PATH e lanciare <b>tools\\check_env.py</b>."],
           ["Il RUN finisce con errore", "Struttura non valida o errore del solutore.", "Eseguire <b>CHECK</b>; leggere <i>log.txt</i> nella cartella del run."],
           ["Simulazione molto lenta", "Mesh troppo fine o banda stretta con struttura grande.", "Ridurre <b>CELLE</b> (<b>PIU' GROSSA</b>) o la banda."],
           ["Non trovo i risultati di ieri", "I run stanno in %APPDATA%\\TornadoEMStudio\\runs.", "<b>STORICO</b> poi <b>CARICA n</b>."],
           ["Schermo troppo sfocato", "Effetto CRT.", "Avviare con <b>--no-crt</b>."]],
          [48, 52, 74])]

# ------------------------------------------------------------------ 10
E += [H1("10. Riferimenti rapidi"),
      TAB([["Voce", "Valore"],
           ["Progetti", "File <b>.emsp.json</b> (APRI / SALVA)."],
           ["Risultati Touchstone", "<b>ESPORTA [file.sNp]</b>."],
           ["Run", "%APPDATA%\\TornadoEMStudio\\runs\\&lt;progetto&gt;\\AAAAMMGG_HHMMSS_nnn"],
           ["openEMS", "Cartella <i>openEMS</i> accanto all'exe; dai sorgenti C:\\opt\\openEMS (o OPENEMS_PATH)."],
           ["Avvio", "<b>TornadoEMStudio.exe [progetto.emsp.json] [--no-crt] [--no-splash]</b>; F11 = schermo intero."],
           ["Guida in linea", "<b>AIUTO</b>, <b>AIUTO EDIT</b>."]],
          [48, 126]),
      Spacer(1, 8),
      P("<b>Tornado Laboratori</b> - Tornado EMStudio v%s" % APP_VERSION, "cap")]

doc.build([Spacer(1, 1)] + E)
print("scritto", OUT)
