"""Genera la pareja de claves VAPID de las notificaciones al celular.

Uso (en tu PC o en el homelab; imprime en TU terminal, no se guarda en ningún archivo):

    uv run python scripts/generate_vapid_keys.py
    # o dentro del contenedor:
    docker compose run --rm --no-deps mcp python scripts/generate_vapid_keys.py

Copia las dos líneas al `.env` del homelab. La privada es un secreto: no la compartas ni la subas
al repositorio. Si la cambias, los celulares suscritos tienen que volver a activar las
notificaciones (el navegador asocia la suscripción a la clave pública).
"""

from puro_pockets.notifier.webpush import generate_vapid_keys


def main() -> None:
    private, public = generate_vapid_keys()
    print("# Notificaciones al celular: pega estas dos líneas en el .env (la privada es secreta)")
    print(f"PUSH_VAPID_PUBLIC_KEY={public}")
    print(f"PUSH_VAPID_PRIVATE_KEY={private}")


if __name__ == "__main__":
    main()
