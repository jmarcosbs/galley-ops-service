from collections import Counter
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Sum

from menu.models import (
    Category,
    CategoryTranslation,
    CustomDish,
    DepartmentChoices,
    Dish,
    DishTranslation,
    SideDish,
    SideDishOption,
)
from nfce.models import NCM
from orders.models import (
    DishOrder,
    DishOrderSideDish,
    Order,
    Ticket,
    TicketSettlement,
    TicketSettlementItem,
    TicketStatus,
)


class Command(BaseCommand):
    help = "Cria dados de demonstração para desenvolvimento."

    LEGACY_CATEGORY_NAME = "DEV - Cardápio demonstrativo"
    LEGACY_DISH_NAME = "DEV - Prato demonstrativo"
    LEGACY_CUSTOM_DISH_NAME = "DEV - Prato customizado"
    LEGACY_RICE_NAME = "DEV - Arroz de demonstração"
    LEGACY_SALAD_NAME = "DEV - Salada de demonstração"
    ORDER_NOTE = "DEV-SEED: pedido de demonstração"
    TICKET_NUMBER = 9901

    CATEGORIES = (
        ("DEV - Entradas", "F9B572", "Starters"),
        ("DEV - Camarões", "E6A4B4", "Shrimp"),
        ("DEV - Moquecas", "B0A695", "Moquecas"),
        ("DEV - Peixes", "007FFF", "Fish"),
        ("DEV - Carnes e aves", "BEADFA", "Meat and poultry"),
        ("DEV - Bebidas", "7CA982", "Drinks"),
    )

    SIDE_DISHES = (
        ("DEV - Arroz branco", LEGACY_RICE_NAME),
        ("DEV - Salada da casa", LEGACY_SALAD_NAME),
        ("DEV - Fritas", None),
        ("DEV - Pirão", None),
        ("DEV - Legumes salteados", None),
    )

    SIDE_OPTIONS = (
        ("seafood", "DEV - Arroz branco", ("DEV - Arroz branco", "DEV - Salada da casa", "DEV - Fritas")),
        ("moqueca", "DEV - Pirão", ("DEV - Arroz branco", "DEV - Salada da casa", "DEV - Pirão")),
        ("grilled", "DEV - Legumes salteados", ("DEV - Arroz branco", "DEV - Salada da casa", "DEV - Legumes salteados")),
    )

    DISHES = (
        {
            "name": "DEV - Camarão ao Alho e Óleo",
            "legacy_name": LEGACY_DISH_NAME,
            "category": "DEV - Entradas",
            "description": "Camarões salteados no alho e azeite.",
            "translation": "Shrimp with garlic and olive oil",
            "translation_description": "Shrimp sautéed with garlic and olive oil.",
            "ncm": "21069090",
            "department": DepartmentChoices.KITCHEN,
            "price": Decimal("84.00"),
            "side_options": ("seafood",),
        },
        {
            "name": "DEV - Lula à Milanesa",
            "category": "DEV - Entradas",
            "description": "Anéis de lula empanados e fritos.",
            "translation": "Breaded calamari",
            "translation_description": "Breaded and fried calamari rings.",
            "ncm": "21069090",
            "department": DepartmentChoices.KITCHEN,
            "price": Decimal("68.00"),
            "side_options": (),
        },
        {
            "name": "DEV - Batata Frita",
            "category": "DEV - Entradas",
            "description": "Porção de batatas fritas crocantes.",
            "translation": "French fries",
            "translation_description": "A serving of crispy French fries.",
            "ncm": "21069090",
            "department": DepartmentChoices.KITCHEN,
            "price": Decimal("32.00"),
            "side_options": (),
        },
        {
            "name": "DEV - Camarão Catupiry",
            "category": "DEV - Camarões",
            "description": "Camarões ao molho cremoso de Catupiry.",
            "translation": "Shrimp with Catupiry cheese",
            "translation_description": "Shrimp served in a creamy Catupiry cheese sauce.",
            "ncm": "21069090",
            "department": DepartmentChoices.KITCHEN,
            "price": Decimal("145.00"),
            "side_options": ("seafood",),
        },
        {
            "name": "DEV - Camarão à Grega",
            "category": "DEV - Camarões",
            "description": "Camarões empanados, gratinados com queijo.",
            "translation": "Greek-style shrimp",
            "translation_description": "Breaded shrimp baked with cheese.",
            "ncm": "21069090",
            "department": DepartmentChoices.KITCHEN,
            "price": Decimal("139.00"),
            "side_options": ("seafood",),
        },
        {
            "name": "DEV - Moqueca de Peixes",
            "category": "DEV - Moquecas",
            "description": "Peixe cozido com tomate, leite de coco e azeite de dendê.",
            "translation": "Fish moqueca",
            "translation_description": "Fish stew with tomato, coconut milk and palm oil.",
            "ncm": "21069090",
            "department": DepartmentChoices.KITCHEN,
            "price": Decimal("128.00"),
            "side_options": ("moqueca",),
        },
        {
            "name": "DEV - Moqueca de Peixes com Camarão",
            "category": "DEV - Moquecas",
            "description": "Peixe e camarões cozidos com tomate e leite de coco.",
            "translation": "Fish and shrimp moqueca",
            "translation_description": "Fish and shrimp stew with tomato and coconut milk.",
            "ncm": "21069090",
            "department": DepartmentChoices.KITCHEN,
            "price": Decimal("159.00"),
            "side_options": ("moqueca",),
        },
        {
            "name": "DEV - Anchova Grelhada",
            "category": "DEV - Peixes",
            "description": "Anchova grelhada na chapa.",
            "translation": "Grilled anchovy",
            "translation_description": "Anchovy grilled on the flat top.",
            "ncm": "21069090",
            "department": DepartmentChoices.KITCHEN,
            "price": Decimal("118.00"),
            "side_options": ("grilled",),
        },
        {
            "name": "DEV - Linguado ao Molho de Alcaparras",
            "category": "DEV - Peixes",
            "description": "Filé de linguado grelhado com molho de alcaparras.",
            "translation": "Flounder with caper sauce",
            "translation_description": "Grilled flounder fillet with caper sauce.",
            "ncm": "21069090",
            "department": DepartmentChoices.KITCHEN,
            "price": Decimal("124.00"),
            "side_options": ("grilled",),
        },
        {
            "name": "DEV - Peixe à Moda da Casa",
            "category": "DEV - Peixes",
            "description": "Filé de peixe com molho da casa.",
            "translation": "House-style fish",
            "translation_description": "Fish fillet served with the house sauce.",
            "ncm": "21069090",
            "department": DepartmentChoices.KITCHEN,
            "price": Decimal("99.00"),
            "side_options": ("grilled",),
        },
        {
            "name": "DEV - Filé ao Molho Madeira",
            "category": "DEV - Carnes e aves",
            "description": "Filé grelhado servido com molho Madeira.",
            "translation": "Beef fillet with Madeira sauce",
            "translation_description": "Grilled beef fillet served with Madeira sauce.",
            "ncm": "21069090",
            "department": DepartmentChoices.KITCHEN,
            "price": Decimal("92.00"),
            "side_options": ("grilled",),
        },
        {
            "name": "DEV - Frango à Parmegiana",
            "category": "DEV - Carnes e aves",
            "description": "Filé de frango empanado com molho de tomate e queijo.",
            "translation": "Chicken parmigiana",
            "translation_description": "Breaded chicken with tomato sauce and cheese.",
            "ncm": "21069090",
            "department": DepartmentChoices.KITCHEN,
            "price": Decimal("78.00"),
            "side_options": ("grilled",),
        },
        {
            "name": "DEV - Suco de Laranja",
            "category": "DEV - Bebidas",
            "description": "Suco de laranja servido gelado.",
            "translation": "Orange juice",
            "translation_description": "Fresh orange juice served chilled.",
            "ncm": "20091200",
            "department": DepartmentChoices.BAR,
            "price": Decimal("14.00"),
            "side_options": (),
        },
        {
            "name": "DEV - Guaraná",
            "category": "DEV - Bebidas",
            "description": "Refrigerante de guaraná, servido gelado.",
            "translation": "Guarana soda",
            "translation_description": "Guarana soda served chilled.",
            "ncm": "22021000",
            "department": DepartmentChoices.BAR,
            "price": Decimal("9.00"),
            "side_options": (),
        },
        {
            "name": "DEV - Cerveja Heineken Longneck",
            "category": "DEV - Bebidas",
            "description": "Cerveja longneck servida gelada.",
            "translation": "Heineken bottled beer",
            "translation_description": "Heineken beer served chilled in a bottle.",
            "ncm": "22030000",
            "department": DepartmentChoices.BAR,
            "price": Decimal("18.00"),
            "side_options": (),
        },
    )

    CUSTOM_DISH = {
        "name": "DEV - Porção Personalizada de Camarão",
        "legacy_name": LEGACY_CUSTOM_DISH_NAME,
        "ncm": "21069090",
        "department": DepartmentChoices.KITCHEN,
        "price": Decimal("28.00"),
    }

    def add_arguments(self, parser):
        parser.add_argument(
            "--username",
            default="devadmin",
            help="Usuário local criado para acessar o app e o admin.",
        )
        parser.add_argument(
            "--password",
            default="devadmin123",
            help="Senha local de desenvolvimento (padrão: devadmin123).",
        )

    def _get_or_create(
        self, model, label, lookup, defaults=None, update_existing=True
    ):
        obj, created = model.objects.get_or_create(
            **lookup,
            defaults=defaults or {},
        )
        if created:
            self.created[label] += 1
            return obj

        if not update_existing:
            self.reused[label] += 1
            return obj

        changed_fields = []
        for field, value in (defaults or {}).items():
            if getattr(obj, field) != value:
                setattr(obj, field, value)
                changed_fields.append(field)

        if changed_fields:
            obj.save(update_fields=changed_fields)
            self.updated[label] += 1
        else:
            self.reused[label] += 1
        return obj

    def _rename_legacy(self, model, label, legacy_name, target_name):
        target = model.objects.filter(name=target_name).first()
        if target is not None or legacy_name is None:
            return target

        legacy = model.objects.filter(name=legacy_name).first()
        if legacy is not None:
            legacy.name = target_name
            legacy.save(update_fields=["name", "updated_at"])
            self.updated[label] += 1
        return legacy

    def _reconcile_settled_quantity(self, dish_order, ordered_quantity=1.0):
        settled_quantity = (
            TicketSettlementItem.objects.filter(
                dish_order=dish_order,
                settlement__canceled=False,
            ).aggregate(total=Sum("quantity"))["total"]
            or 0
        )
        remaining_quantity = max(0.0, ordered_quantity - float(settled_quantity))
        if dish_order.quantity != remaining_quantity:
            dish_order.quantity = remaining_quantity
            dish_order.save(update_fields=["quantity", "updated_at"])
            self.updated["saldo do item de pedido"] += 1

    def _get_or_create_user(self, username, password):
        defaults = {
            "email": f"{username}@example.test",
            "first_name": "Usuário",
            "last_name": "de Desenvolvimento",
            "is_active": True,
            "is_staff": True,
            "is_superuser": True,
        }
        user = User.objects.filter(username=username).first()
        if user is None:
            user = User(username=username, **defaults)
            user.set_password(password)
            user.save()
            self.created["usuário"] += 1
            return user

        changed_fields = []
        for field, value in defaults.items():
            if getattr(user, field) != value:
                setattr(user, field, value)
                changed_fields.append(field)
        password_changed = not user.check_password(password)
        if password_changed:
            user.set_password(password)
            changed_fields.append("password")

        if changed_fields:
            user.save(update_fields=changed_fields)
            self.updated["usuário"] += 1
        else:
            self.reused["usuário"] += 1
        return user

    def _get_or_create_ticket(self, user):
        ticket = (
            Ticket.objects.filter(
                number=self.TICKET_NUMBER,
                is_outside=False,
                created_by=user,
                orders__note=self.ORDER_NOTE,
            )
            .distinct()
            .first()
        )
        if ticket is not None:
            self.reused["ticket"] += 1
            return ticket

        active_number_in_use = Ticket.objects.filter(
            number=self.TICKET_NUMBER,
            is_outside=False,
            status__in=[TicketStatus.OPEN, TicketStatus.PARTIALLY_CLOSED],
        ).exists()
        if active_number_in_use:
            raise CommandError(
                f"A mesa {self.TICKET_NUMBER} já possui um ticket em aberto; "
                "libere esse número ou escolha outra mesa antes de rodar o seed."
            )

        existing_seed_user_ticket = Ticket.objects.filter(
            number=self.TICKET_NUMBER,
            is_outside=False,
            created_by=user,
        ).exists()
        if existing_seed_user_ticket:
            raise CommandError(
                f"A mesa {self.TICKET_NUMBER} já tem um ticket do usuário "
                f"{user.username} que não parece pertencer ao seed."
            )

        ticket = Ticket.objects.create(
            number=self.TICKET_NUMBER,
            is_outside=False,
            created_by=user,
            status=TicketStatus.OPEN,
        )
        self.created["ticket"] += 1
        return ticket

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_dev só pode ser executado com DEBUG=True.")
        username = options["username"].strip()
        if not username:
            raise CommandError("Informe um usuário não vazio com --username.")
        if not options["password"]:
            raise CommandError("Informe uma senha não vazia com --password.")

        self.created = Counter()
        self.updated = Counter()
        self.reused = Counter()

        with transaction.atomic():
            user = self._get_or_create_user(username, options["password"])
            self._rename_legacy(
                Category,
                "categoria",
                self.LEGACY_CATEGORY_NAME,
                self.CATEGORIES[0][0],
            )
            categories = {}
            for name, color, english_name in self.CATEGORIES:
                category = self._get_or_create(
                    Category,
                    "categoria",
                    {"name": name},
                    {"color": color},
                )
                categories[name] = category
                self._get_or_create(
                    CategoryTranslation,
                    "tradução de categoria",
                    {"category": category, "language": "en-US"},
                    {"name": english_name},
                )

            sides = {}
            for name, legacy_name in self.SIDE_DISHES:
                self._rename_legacy(
                    SideDish, "acompanhamento", legacy_name, name
                )
                sides[name] = self._get_or_create(
                    SideDish,
                    "acompanhamento",
                    {"name": name},
                    {"is_available": True},
                )

            side_options = {}
            for key, default_name, member_names in self.SIDE_OPTIONS:
                option = self._get_or_create(
                    SideDishOption,
                    "opção de acompanhamento",
                    {"default_side_dish": sides[default_name]},
                )
                option.side_dishes.set([sides[name] for name in member_names])
                side_options[key] = option

            required_ncm_codes = {dish["ncm"] for dish in self.DISHES}
            required_ncm_codes.add(self.CUSTOM_DISH["ncm"])
            ncms = {
                ncm.code: ncm
                for ncm in NCM.objects.filter(code__in=required_ncm_codes)
            }
            missing_ncm_codes = required_ncm_codes - ncms.keys()
            if missing_ncm_codes:
                missing = ", ".join(sorted(missing_ncm_codes))
                raise CommandError(
                    f"NCMs {missing} não encontrados. Aplique as migrations "
                    "do serviço antes de executar o seed."
                )

            dishes = {}
            for data in self.DISHES:
                self._rename_legacy(
                    Dish,
                    "prato",
                    data.get("legacy_name"),
                    data["name"],
                )
                dish = self._get_or_create(
                    Dish,
                    "prato",
                    {"name": data["name"]},
                    {
                        "description": data["description"],
                        "ncm": ncms[data["ncm"]],
                        "category": categories[data["category"]],
                        "department": data["department"],
                        "price": data["price"],
                        "is_available": True,
                        "show_on_public_menu": True,
                    },
                )
                dish.side_dish_options.set(
                    [side_options[key] for key in data["side_options"]]
                )
                self._get_or_create(
                    DishTranslation,
                    "tradução de prato",
                    {"dish": dish, "language": "en-US"},
                    {
                        "name": data["translation"],
                        "description": data["translation_description"],
                    },
                )
                dishes[data["name"]] = dish

            self._rename_legacy(
                CustomDish,
                "prato customizado",
                self.CUSTOM_DISH["legacy_name"],
                self.CUSTOM_DISH["name"],
            )
            custom_dish = self._get_or_create(
                CustomDish,
                "prato customizado",
                {"name": self.CUSTOM_DISH["name"]},
                {
                    "ncm": ncms[self.CUSTOM_DISH["ncm"]],
                    "department": self.CUSTOM_DISH["department"],
                    "price": self.CUSTOM_DISH["price"],
                },
            )

            ticket = self._get_or_create_ticket(user)
            order = self._get_or_create(
                Order,
                "pedido",
                {"ticket": ticket, "waiter": user, "note": self.ORDER_NOTE},
            )
            sale_lines = (
                {
                    "name": self.DISHES[0]["name"],
                    "price": Decimal("84.00"),
                    "note": "Acompanhamento: arroz branco",
                    "side_option": "seafood",
                    "side_dishes": ("DEV - Arroz branco",),
                },
                {
                    "custom_dish": custom_dish,
                    "price": Decimal("28.00"),
                    "note": "Porção personalizada",
                    "side_option": None,
                    "side_dishes": (),
                },
                {
                    "name": "DEV - Moqueca de Peixes com Camarão",
                    "price": Decimal("159.00"),
                    "note": "Acompanhamentos: arroz e pirão",
                    "side_option": "moqueca",
                    "side_dishes": ("DEV - Arroz branco", "DEV - Pirão"),
                },
                {
                    "name": "DEV - Filé ao Molho Madeira",
                    "price": Decimal("92.00"),
                    "note": "Acompanhamentos: arroz e legumes",
                    "side_option": "grilled",
                    "side_dishes": (
                        "DEV - Arroz branco",
                        "DEV - Legumes salteados",
                    ),
                },
                {
                    "name": "DEV - Suco de Laranja",
                    "price": Decimal("14.00"),
                    "note": "Bebida",
                    "side_option": None,
                    "side_dishes": (),
                },
            )
            order_items = []
            for line in sale_lines:
                regular_dish = line.get("name")
                custom_item = line.get("custom_dish")
                dish_order = self._get_or_create(
                    DishOrder,
                    "item de pedido",
                    {
                        "order": order,
                        "dish": dishes[regular_dish] if regular_dish else None,
                        "custom_dish": custom_item,
                    },
                    {"quantity": 1.0, "note": line["note"]},
                    update_existing=False,
                )
                option = (
                    side_options[line["side_option"]]
                    if line["side_option"]
                    else None
                )
                for side_name in line["side_dishes"]:
                    self._get_or_create(
                        DishOrderSideDish,
                        "acompanhamento selecionado",
                        {
                            "dish_order": dish_order,
                            "side_dish": sides[side_name],
                        },
                        {"option": option},
                    )
                order_items.append((dish_order, line))

            full_value = sum(
                (line["price"] for _, line in order_items), Decimal("0.00")
            )
            settlement = self._get_or_create(
                TicketSettlement,
                "liquidação",
                {
                    "ticket": ticket,
                    "settled_by": user,
                    "is_partial": False,
                    "canceled": False,
                },
                {
                    "full_value": full_value,
                    "additions_value": Decimal("0.00"),
                    "discounts_value": Decimal("0.00"),
                    "final_value": full_value,
                },
            )
            for order_item, line in order_items:
                self._get_or_create(
                    TicketSettlementItem,
                    "item liquidado",
                    {"settlement": settlement, "dish_order": order_item},
                    {"dish_order_price": line["price"], "quantity": 1.0},
                )

            for order_item, _ in order_items:
                self._reconcile_settled_quantity(order_item)
            ticket.refresh_status_from_orders()

        self.stdout.write(
            self.style.SUCCESS(
                f"Seed dev concluído para {user.username}. "
                f"Criados: {sum(self.created.values())}; "
                f"atualizados: {sum(self.updated.values())}; "
                f"reutilizados: {sum(self.reused.values())}."
            )
        )

