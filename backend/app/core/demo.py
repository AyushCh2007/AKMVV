from uuid import UUID, uuid5

DEMO_SHOP_ID = UUID("670f29ce-ce41-5f43-a731-722bc3817aea")


def seed_id(name: str) -> UUID:
    return uuid5(DEMO_SHOP_ID, name)
