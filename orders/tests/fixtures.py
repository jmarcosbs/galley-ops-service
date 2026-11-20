from datetime import date

from django.contrib.auth import get_user_model

from menu.models import Category, Dish
from nfce.models import NCM


def waiter(name="waiter"):
    return get_user_model().objects.create_user(username=name)


def dish(name="Batata frita"):
    ncm, _ = NCM.objects.get_or_create(
        code="12345678",
        defaults=dict(
            description="Test",
            national_tax=0,
            import_tax=0,
            state_tax=0,
            municipal_tax=0,
            vigency_start=date(2020, 1, 1),
            vigency_end=date(2030, 1, 1),
        ),
    )
    category, _ = Category.objects.get_or_create(
        name="Porções", defaults=dict(color="000000")
    )
    return Dish.objects.create(
        name=name, category=category, ncm=ncm, department="kitchen", price="20.00"
    )


def payload(item):
    return dict(
        ticket=12,
        is_outside=False,
        general_note=None,
        dishes=[
            dict(dish_uuid=item.uuid, amount=2, dish_note="Sem sal", side_dishes=[])
        ],
    )
