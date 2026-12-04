import os
from urllib.parse import urlsplit


def main() -> None:
    required = ("UI_URL", "SOAP_URL", "UI_USER", "UI_PASSWORD", "SOAP_USER", "SOAP_PASSWORD")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise SystemExit("Задайте защищённые переменные GitLab: " + ", ".join(missing))

    # Регулярный прогон передаёт учётные данные только по защищённым адресам.
    for key in ("UI_URL", "SOAP_URL"):
        location = urlsplit(os.environ[key])
        if location.scheme != "https" or not location.hostname or location.username:
            raise SystemExit(f"{key} должен быть HTTPS-адресом без встроенных учётных данных")


if __name__ == "__main__":
    main()
