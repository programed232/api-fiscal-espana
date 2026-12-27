import os
import re
import secrets
from decimal import Decimal, ROUND_HALF_UP

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(
    title="API Fiscal y Bancaria España",
    description=(
        "Validación de formato y dígitos de control de DNI, NIE, CIF e IBAN españoles, "
        "y cálculo de IVA/IRPF. No comprueba que el documento o la cuenta existan."
    ),
    version="1.1.0",
)

LETRAS_DNI = "TRWAGMYFPDXBNJZSQVHLCKE"
LETRAS_CONTROL_CIF = "JABCDEFGHI"

TIPOS_SOCIEDAD_CIF = {
    "A": "Sociedad Anónima (S.A.)",
    "B": "Sociedad de Responsabilidad Limitada (S.L.)",
    "C": "Sociedad Colectiva",
    "D": "Sociedad Comanditaria",
    "E": "Comunidad de Bienes / Herencia Yacente",
    "F": "Sociedad Cooperativa",
    "G": "Asociación / Fundación",
    "H": "Comunidad de Propietarios",
    "J": "Sociedad Civil",
    "N": "Entidad Extranjera",
    "P": "Corporación Local (Ayuntamiento/Diputación)",
    "Q": "Organismo Público",
    "R": "Congregación o Institución Religiosa",
    "S": "Órgano de la Administración del Estado / CCAA",
    "U": "Unión Temporal de Empresas (UTE)",
    "V": "Otros tipos no definidos",
    "W": "Establecimiento permanente de entidad no residente",
}

BANCOS_ESPANA = {
    "0049": "Banco Santander",
    "2100": "CaixaBank",
    "0182": "BBVA",
    "0081": "Banco Sabadell",
    "0128": "Bankinter",
    "2080": "Abanca",
    "2085": "Ibercaja",
    "2103": "Unicaja Banco",
    "3058": "Cajamar Caja Rural",
    "1465": "ING España",
    "0073": "Openbank",
    "0239": "EVO Banco",
    "3035": "Laboral Kutxa",
}


class DocumentoRequest(BaseModel):
    documento: str = Field(max_length=30)


class IbanRequest(BaseModel):
    iban: str = Field(max_length=50)


class ImpuestosRequest(BaseModel):
    base_imponible: float = Field(allow_inf_nan=False, ge=-1e12, le=1e12)
    tipo_iva: float = Field(21.0, ge=0, le=100)
    tipo_irpf: float = Field(0.0, ge=0, le=100)


def comprobar_clave(x_api_key: str = Header(default="")):
    """Exige la cabecera X-API-Key solo si existe la variable de entorno API_KEY."""
    clave = os.getenv("API_KEY")
    if clave and not secrets.compare_digest(x_api_key.encode(), clave.encode()):
        raise HTTPException(status_code=401, detail="Clave de API no válida.")


def dinero(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def comprobar_nif_nie_cif(doc: str) -> dict:
    limpio = re.sub(r"[\s\-\.]", "", doc or "").upper()
    if len(limpio) != 9:
        return {"valido": False, "documento": limpio, "motivo": "Debe tener exactamente 9 caracteres."}

    # 1. DNI o NIE
    if re.match(r"^[0-9XYZ][0-9]{7}[A-Z]$", limpio):
        tipo = "NIE" if limpio[0] in "XYZ" else "DNI"
        mapa_nie = {"X": "0", "Y": "1", "Z": "2"}
        numero = mapa_nie.get(limpio[0], limpio[0]) + limpio[1:8]
        letra_esperada = LETRAS_DNI[int(numero) % 23]
        es_valido = limpio[8] == letra_esperada
        return {
            "valido": es_valido,
            "tipo": tipo,
            "documento": limpio,
            "letra_control_correcta": letra_esperada,
            "motivo": "Documento válido." if es_valido else "La letra de control no coincide.",
        }

    # 2. CIF (empresas y entidades)
    if re.match(r"^[ABCDEFGHJNPQRSUVW][0-9]{7}[0-9A-J]$", limpio):
        letra_org = limpio[0]
        digitos = limpio[1:8]
        control = limpio[8]

        suma_pares = sum(int(digitos[i]) for i in range(1, 7, 2))
        suma_impares = 0
        for i in range(0, 7, 2):
            doble = int(digitos[i]) * 2
            suma_impares += (doble // 10) + (doble % 10)

        unidad = (10 - ((suma_pares + suma_impares) % 10)) % 10
        control_num = str(unidad)
        control_letra = LETRAS_CONTROL_CIF[unidad]

        if letra_org in "NPQRSW":
            es_valido = control == control_letra
        elif letra_org in "ABEH":
            es_valido = control == control_num
        else:
            es_valido = control in (control_num, control_letra)

        return {
            "valido": es_valido,
            "tipo": "CIF",
            "documento": limpio,
            "forma_juridica": TIPOS_SOCIEDAD_CIF.get(letra_org, "Entidad jurídica"),
            "motivo": "CIF válido." if es_valido else "Dígito o letra de control incorrectos.",
        }

    return {"valido": False, "documento": limpio, "motivo": "Formato no reconocido como DNI, NIE ni CIF."}


@app.get("/")
def inicio():
    return {"estado": "activa", "servicio": "API Fiscal y Bancaria España"}


@app.post("/validar-documento", dependencies=[Depends(comprobar_clave)])
def validar_documento(datos: DocumentoRequest):
    return comprobar_nif_nie_cif(datos.documento)


@app.post("/validar-iban", dependencies=[Depends(comprobar_clave)])
def validar_iban(datos: IbanRequest):
    iban = re.sub(r"\s+", "", datos.iban).upper()
    if not re.match(r"^ES[0-9]{22}$", iban):
        return {"valido": False, "iban": iban, "motivo": "Un IBAN español debe empezar por ES y tener 24 caracteres."}

    reordenado = iban[4:] + iban[:4]
    numerico = "".join(str(ord(c) - 55) if c.isalpha() else c for c in reordenado)
    es_valido = int(numerico) % 97 == 1
    codigo_banco = iban[4:8]

    return {
        "valido": es_valido,
        "iban_formateado": " ".join(iban[i:i + 4] for i in range(0, 24, 4)),
        "codigo_entidad": codigo_banco,
        "entidad_bancaria": BANCOS_ESPANA.get(codigo_banco, "Otra entidad financiera en España"),
        "motivo": "IBAN español válido." if es_valido else "Dígitos de control IBAN incorrectos.",
    }


@app.post("/calcular-factura", dependencies=[Depends(comprobar_clave)])
def calcular_factura(datos: ImpuestosRequest):
    base = dinero(Decimal(str(datos.base_imponible)))
    cuota_iva = dinero(base * Decimal(str(datos.tipo_iva)) / 100)
    retencion_irpf = dinero(base * Decimal(str(datos.tipo_irpf)) / 100)
    total = base + cuota_iva - retencion_irpf
    return {
        "base_imponible_eur": float(base),
        "iva_porcentaje": datos.tipo_iva,
        "cuota_iva_eur": float(cuota_iva),
        "irpf_porcentaje": datos.tipo_irpf,
        "retencion_irpf_eur": float(retencion_irpf),
        "total_factura_eur": float(total),
    }
