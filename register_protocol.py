"""Registra o desregistra el protocolo ``musicaDL://`` en Windows.

Uso::

    .venv\\Scripts\\python.exe register_protocol.py
    .venv\\Scripts\\python.exe register_protocol.py --unregister
    .venv\\Scripts\\python.exe register_protocol.py --status

El registro se hace en HKEY_CURRENT_USER, por lo que no requiere permisos
de administrador.
"""
from __future__ import annotations

import argparse

from app.utils import protocol


def status() -> bool:
    if not protocol.available():
        print("Este script solo funciona en Windows.")
        return False
    if protocol.is_registered():
        print("El protocolo esta registrado.")
        print(f"  Comando: {protocol.current_command()}")
        return True
    print("El protocolo NO esta registrado.")
    return False


def register() -> bool:
    try:
        protocol.register()
    except Exception as e:
        print(f"No se pudo registrar el protocolo: {e}")
        return False
    print("Protocolo registrado correctamente.")
    print(f"  Clave:   HKCU\\{protocol.REG_PATH}")
    print(f"  Comando: {protocol.current_command()}")
    print()
    print("Prueba en el navegador o con: start musicaDL://https://youtu.be/VIDEO")
    return True


def unregister() -> bool:
    try:
        removed = protocol.unregister()
    except Exception as e:
        print(f"No se pudo desregistrar el protocolo: {e}")
        return False
    if removed:
        print("Protocolo desregistrado.")
        return True
    print("El protocolo no estaba registrado.")
    return False


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Registra el protocolo musicaDL:// en Windows."
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--unregister", action="store_true",
                       help="Elimina el protocolo del registro.")
    group.add_argument("--status", action="store_true",
                       help="Muestra si el protocolo esta registrado.")
    args = parser.parse_args()

    if not protocol.available():
        print("Este script solo funciona en Windows.")
        return 1
    if args.unregister:
        return 0 if unregister() else 1
    if args.status:
        return 0 if status() else 1
    return 0 if register() else 1


if __name__ == "__main__":
    raise SystemExit(main())
