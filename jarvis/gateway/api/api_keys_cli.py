import argparse
from jarvis.gateway.api.api_keys import ApiKeyStore


def main() -> None:
    parser = argparse.ArgumentParser(description="JARVIS API key manager")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_create = sub.add_parser("create", help="Создать новый ключ")
    p_create.add_argument("name", help="Имя ключа")
    p_create.add_argument(
        "--ttl", type=int, default=None,
        help="Срок жизни в днях (по умолчанию — бессрочный)",
    )
    p_create.add_argument(
        "--ips", type=str, default=None,
        help="Разрешённые IP через запятую, напр. '127.0.0.1,192.168.1.5'",
    )

    sub.add_parser("list", help="Список ключей")

    p_revoke = sub.add_parser("revoke", help="Отозвать ключ")
    p_revoke.add_argument("name", help="Имя ключа")

    args = parser.parse_args()
    store = ApiKeyStore()

    if args.cmd == "create":
        raw = store.create(args.name, ttl_days=args.ttl, allowed_ips=args.ips)
        print(f"Ключ '{args.name}' создан. СКОПИРУЙТЕ СЕЙЧАС:")
        print(f"\n  {raw}\n")
        print(f"Срок действия: {'бессрочный' if not args.ttl else f'{args.ttl} дн.'}")
        print(f"Разрешённые IP: {args.ips or 'любой'}")
    elif args.cmd == "list":
        keys = store.list_keys()
        if not keys:
            print("Ключей нет.")
            return
        print(f"{'ID':<4} {'Имя':<25} {'Истекает':<20} {'IP':<30} {'Статус'}")
        print("-" * 110)
        for k in keys:
            status = "REVOKED" if k["revoked"] else "active"
            exp = (k.get("expires_at") or "—")[:19]
            ips = k.get("allowed_ips") or "any"
            print(
                f"{k['id']:<4} {k['name']:<25} "
                f"{exp:<20} {ips:<30} {status}"
            )
    elif args.cmd == "revoke":
        if store.revoke(args.name):
            print(f"Ключ '{args.name}' отозван.")
        else:
            print(f"Ключ '{args.name}' не найден.")


if __name__ == "__main__":
    main()