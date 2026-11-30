import re

def clean_text(text: str) -> str:
    """
    Normaliza razones sociales y nombres de depositantes para comparaciones difusas.
    """
    if not text or not isinstance(text, str):
        return ""
    
    #1. Convertir a mayúsculas
    text = text.upper().strip()
    
    #2. Corregir caracteres corruptos de bancos
    text = text.replace("Ã‘", "Ñ").replace("Ã¡", "Á").replace("Ã©", "É").replace("Ã­", "Í").replace("Ã³", "Ó").replace("Ãº", "Ú").replace("#", "Ñ")
    
    #3. Remover acentos/tildes y convertir ENYE a N (para que
    # "MUÑOZ" del banco matchee con "MUNOZ" del ERP y viceversa)
    replacements = (("Á", "A"), ("É", "E"), ("Í", "I"), ("Ó", "O"), ("Ú", "U"), ("Ñ", "N"))
    for a, b in replacements:
        text = text.replace(a, b)
        
    #4. Eliminar sufijos legales y corporativos comunes en El Salvador
    suffixes = [
        r"\bS\.?A\.?\b", r"\bC\.?V\.?\b", r"\bDE C\.?V\.?\b", r"\bS\.?A\.? DE C\.?V\.?\b",
        r"\bSOCIEDAD ANONIMA\b", r"\bCAPITAL VARIABLE\b", r"\bDE EL SALVADOR\b",
        r"\bLIMITADA\b", r"\bLTD\b", r"\bINC\b"
    ]
    for suffix in suffixes:
        text = re.sub(suffix, "", text)
    
    #5. Remover caracteres especiales y espacios multiples
    text = re.sub(r"[^A-Z0-9\s]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    
    return text