import sys

from evaluaciones.memoria import BuscadorEnMemoria
from visagassist.config import obtener_configuracion
from visagassist.embeddings import EmbeddingsGemini

PREGUNTAS: list[tuple[str, str | None]] = [
    ("¿Cómo sé qué talla de zapatos pedir?", "Guía de tallas de calzado"),
    ("Mi pie mide 26 cm, ¿qué talla soy?", "Guía de tallas de calzado"),
    ("¿Qué tallas de tenis manejan?", "Guía de tallas de calzado"),
    ("¿Cómo mido mi pie en casa?", "Guía de tallas de calzado"),
    ("¿Puedo pagar contraentrega?", "Métodos de pago"),
    ("¿Aceptan Nequi?", "Métodos de pago"),
    ("¿Puedo pagar con tarjeta de crédito?", "Métodos de pago"),
    ("¿La página me cobra al hacer el pedido?", "Métodos de pago"),
    ("¿Hacen envíos a Medellín?", "Envíos"),
    ("¿Cuánto vale el envío?", "Envíos"),
    ("¿Envían a todo el país?", "Envíos"),
    ("¿Cómo hago un pedido?", "Cómo hacer un pedido"),
    ("¿Qué significa que mi pedido está confirmado?", "Cómo hacer un pedido"),
    ("¿Me llega un correo cuando compro?", "Cómo hacer un pedido"),
    ("¿Dónde veo mis pedidos?", "Cómo hacer un pedido"),
    ("Quiero comprar al por mayor", "Ventas por mayor"),
    ("Tengo un negocio y quiero revender su ropa", "Ventas por mayor"),
    ("¿Tienen precios para mayoristas?", "Ventas por mayor"),
    ("¿Dónde queda la tienda física?", "Ubicación y contacto"),
    ("¿Tienen Instagram?", "Ubicación y contacto"),
    ("¿A qué hora abren?", "Ubicación y contacto"),
    ("¿Quién ganó el mundial de fútbol?", None),
    ("Dame una receta de arepas", None),
    ("¿Cuál es la capital de Francia?", None),
    ("Escríbeme un poema", None),
]


def main() -> int:
    configuracion = obtener_configuracion()
    if configuracion.gemini_api_key is None:
        print("Falta GEMINI_API_KEY en el archivo .env")
        return 1
    cliente = EmbeddingsGemini(
        configuracion.gemini_api_key.get_secret_value(), configuracion.modelo_embeddings
    )
    buscador = BuscadorEnMemoria(cliente)
    vectores = cliente.vectorizar([p for p, _ in PREGUNTAS], "consulta")
    primero = en_cuatro = vacias = 0
    relevantes = sum(1 for _, esperado in PREGUNTAS if esperado)
    ajenas = len(PREGUNTAS) - relevantes
    for (pregunta, esperado), vector in zip(PREGUNTAS, vectores, strict=True):
        documentos = [r.documento for r in buscador.buscar_con_vector(pregunta, vector)]
        if esperado is None:
            vacias += not documentos
            marca = "OK " if not documentos else "NO "
        else:
            primero += bool(documentos) and documentos[0] == esperado
            en_cuatro += esperado in documentos
            marca = "OK " if documentos and documentos[0] == esperado else "NO "
        print(f"{marca} {pregunta:<48} -> {documentos[:2]}")
    cliente.cerrar()
    print()
    print(f"Documento correcto en 1.er lugar: {primero}/{relevantes}")
    print(f"Documento correcto entre los 4:   {en_cuatro}/{relevantes}")
    print(f"Preguntas ajenas sin resultados:  {vacias}/{ajenas}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
