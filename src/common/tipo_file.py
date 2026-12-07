'''
A11 inc.2 - Tipo "vero" di un file dai suoi byte (firma), condiviso dai lettori che
NON usano pytsk3 (archivi, backup, dfVFS). Serve a classificare dalla firma e non
dall'estensione: la categoria risultante alimenta classifica_utilita.

categoria_da_mime qui replica volutamente quella di e01_readers/helpers.py: così E01 e
mobile danno la STESSA categoria per lo stesso MIME. (Da unificare in un unico posto in
un passo successivo, quando helpers importerà da common.)
'''

import magic

# mime dei file "contenitore" (archivi e mailbox)
MIME_CONTENITORI = {
    "application/zip", "application/gzip", "application/x-gzip",
    "application/x-7z-compressed", "application/x-tar", "application/x-rar",
    "application/vnd.ms-outlook",                     # PST
}


def categoria_da_mime(mime):
    """Traduce un MIME in categoria di elaborazione (documento/immagine/audio_video/contenitore/...)."""
    if mime in MIME_CONTENITORI:
        return "contenitore"
    if mime.startswith("image/"):
        return "immagine"
    if mime.startswith(("audio/", "video/")):
        return "audio_video"
    if (mime.startswith("text/")
            or "officedocument" in mime                   # docx, xlsx, pptx
            or mime in ("application/msword", "application/vnd.ms-excel", "application/vnd.ms-powerpoint")
            or mime in ("application/pdf", "application/rtf", "application/CDFV2", "application/x-ole-storage")):
        return "documento"
    if mime in ("application/octet-stream", "application/x-empty"):
        return "sconosciuto"                              # libmagic non ha riconosciuto nulla
    return "altro"


def mime_e_categoria(primi_byte):
    """Dai primi byte di un file restituisce (mime, categoria). Usa la firma (libmagic), non l'estensione."""
    mime = magic.from_buffer(primi_byte, mime=True)
    return mime, categoria_da_mime(mime)
