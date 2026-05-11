import argparse

from app import create_app
from app.demo_seed import seed_demo_data


def main():
    parser = argparse.ArgumentParser(
        description="Наполнение ProBank реалистичными демонстрационными данными."
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Очистить все прикладные данные и загрузки перед повторным наполнением.",
    )
    args = parser.parse_args()

    app = create_app()
    with app.app_context():
        summary = seed_demo_data(reset=args.reset)

    print(
        "Демо-данные ProBank обновлены: "
        + ", ".join(f"{key}={value}" for key, value in summary.items())
    )


if __name__ == "__main__":
    main()
