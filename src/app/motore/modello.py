'''
Modello dati unico del motore: Evidenza (cosa è stato riconosciuto), Voce (riga
d'albero) e Record (elemento estratto). `normalizza_voce` porta i due schemi di
voce usati dai lettori (quello "leggero" mobile/dischi e quello ricco "E01/F10")
verso la `Voce` comune.
'''
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class Evidenza:
    """Un'evidenza riconosciuta da `scopri` (il "cosa c'è")."""
    id: str
    percorso: str
    formato: str
    strato: str = ""
    riconosciuto_da: str = ""
    tipo_voce: str = "file"                 # file | cartella
    segmenti: list = field(default_factory=list)
    mime: Optional[str] = None
    descrizione: Optional[str] = None
    cifrato: bool = False
    gestito: bool = False
    adattatore: Optional[str] = None
    motivo: Optional[str] = None            # perché non gestita, se gestito=False
    meta: dict = field(default_factory=dict)  # metadati del dispositivo (modello/OS…), valorizzati in estrazione


@dataclass
class Voce:
    """Una riga dell'albero di un'evidenza (il "resoconto" + base per la selezione)."""
    id: str
    evidenza_id: str
    percorso: str
    tipo: str = "file"                      # file | cartella | link
    dimensione: Optional[int] = None
    date: dict = field(default_factory=dict)
    mime: Optional[str] = None
    categoria: Optional[str] = None
    utilita: Optional[str] = None           # utile | scartabile | da_approfondire | None
    motivo_utilita: Optional[str] = None
    cancellato: bool = False
    cifrato: bool = False
    sorgente: Optional[dict] = None         # localizzatore byte; None per cartelle/artefatti FS
    hash: Optional[dict] = None
    extra: dict = field(default_factory=dict)   # specifico: fileID/dominio iOS, inode/offset E01...


@dataclass
class Record:
    """Un elemento estratto (testo, messaggio, posizione, evento, ...). Mantiene la provenienza."""
    id: str
    evidenza_id: str
    tipo_record: str                        # testo | messaggio | ... | errore
    estrattore: str
    voce_id: Optional[str] = None           # None per artefatti d'immagine (es. Event Log)
    derivato: bool = True                   # "lead, non prova": convenzione di provenienza
    data: Optional[str] = None              # ISO-8601 UTC, per la timeline (opz.)
    provenienza: dict = field(default_factory=dict)
    dati: dict = field(default_factory=dict)


def normalizza_voce(d: dict, evidenza_id: str) -> Voce:
    """Costruisce una `Voce` da un dizionario-voce di un lettore, unificando i due schemi:
    - "leggero" (mobile/dischi): chiave `tipo` (file|cartella|link), `sorgente`, `categoria`...
    - "E01/F10": chiave `tipo_voce` (file|cartella), più campi (inode, offset, destinazione...).
    `id` preserva gli identificatori disambiguati del lettore (partizione, inode, stream, flag
    cancellato) per evitare collisioni `INSERT OR REPLACE` nella tabella `voci`."""
    percorso = d.get("percorso", "")
    tipo = d.get("tipo") or d.get("tipo_voce") or "file"
    raw_id = d.get("id")
    if raw_id:
        raw_str = str(raw_id)
        vid = raw_str if raw_str.startswith(f"{evidenza_id}:") else f"{evidenza_id}:{raw_str}"
    elif any(k in d for k in ("offset_partizione", "inode", "stream", "spec_index")) or d.get("cancellato"):
        part = d.get("offset_partizione", d.get("spec_index", ""))
        inode = d.get("inode", "")
        stream = d.get("stream", "")
        canc = int(bool(d.get("cancellato", False)))
        vid = f"{evidenza_id}:{part}:{inode}:{stream}:{canc}:{percorso}"
    else:
        vid = f"{evidenza_id}:{percorso}"

    extra = dict(d.get("extra") or {})
    for k in ("inode", "offset_partizione", "tipo_fs", "fuso_date_locali",
              "duplicato_di", "hash_evidenza", "fileID", "dominio", "stream"):
        if d.get(k) is not None:
            extra.setdefault(k, d[k])

    return Voce(
        id=vid,
        evidenza_id=evidenza_id,
        percorso=percorso,
        tipo=tipo,
        dimensione=d.get("dimensione"),
        date=d.get("date") or {},
        mime=d.get("mime"),
        categoria=d.get("categoria"),
        utilita=d.get("utilita"),
        motivo_utilita=d.get("motivo_utilita") or d.get("motivo"),
        cancellato=bool(d.get("cancellato", False)),
        cifrato=bool(d.get("cifrato", False)),
        sorgente=d.get("sorgente"),
        hash=d.get("hash"),
        extra=extra,
    )
