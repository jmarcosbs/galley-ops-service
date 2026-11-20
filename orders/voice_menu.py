from ai.schemas import MenuDish, MenuOption, MenuSnapshot
from menu.models import Dish


def get_voice_menu() -> MenuSnapshot:
    dishes = []
    for dish in Dish.objects.filter(is_available=True).prefetch_related(
        "side_dish_options__side_dishes"
    ):
        options = []
        for option in dish.side_dish_options.all():
            choices = {
                str(s.uuid): s.name for s in option.side_dishes.all() if s.is_available
            }
            default = option.default_side_dish
            options.append(
                MenuOption(
                    id=option.uuid,
                    choices=choices,
                    default_id=default.uuid
                    if default and str(default.uuid) in choices
                    else None,
                )
            )
        dishes.append(MenuDish(id=dish.uuid, name=dish.name, options=options))
    return MenuSnapshot(dishes=dishes)
