"""A minimal Archipelago world for tests: four regions, 11 locations, one event."""

from BaseClasses import Item, ItemClassification, Location, LocationProgressType, Region
from worlds.AutoWorld import World

BASE_ID = 7_770_000

PROGRESSION = ["Cave Key", "Left Half", "Right Half", "Lamp"]
FILLER = "Rupee"
ITEM_NAME_TO_ID = {name: BASE_ID + i for i, name in enumerate([*PROGRESSION, FILLER])}

REGION_LOCATIONS = {
    "Menu": ["Free 1", "Free 2", "Junk Spot"],
    "Cave": ["Cave 1", "Cave 2", "Cave 3"],
    "Vault": ["Vault 1", "Vault 2", "Vault 3", "Vault 4"],
    "Tower": ["Tower 1"],
}
LOCATION_NAME_TO_ID = {
    name: BASE_ID + i
    for i, name in enumerate(n for names in REGION_LOCATIONS.values() for n in names)
}


class MVTItem(Item):
    game = "MVT Test World"


class MVTLocation(Location):
    game = "MVT Test World"


class MVTTestWorld(World):
    """Test-only game used by Multiverse Tracker's suite."""

    game = "MVT Test World"
    item_name_to_id = ITEM_NAME_TO_ID
    location_name_to_id = LOCATION_NAME_TO_ID

    def create_item(self, name: str) -> MVTItem:
        classification = (
            ItemClassification.progression
            if name in PROGRESSION
            else ItemClassification.filler
        )
        return MVTItem(name, classification, ITEM_NAME_TO_ID[name], self.player)

    def create_regions(self) -> None:
        regions = {
            name: Region(name, self.player, self.multiworld)
            for name in REGION_LOCATIONS
        }
        for name, region in regions.items():
            for location_name in REGION_LOCATIONS[name]:
                location = MVTLocation(
                    self.player,
                    location_name,
                    LOCATION_NAME_TO_ID[location_name],
                    region,
                )
                if location_name == "Junk Spot":
                    location.progress_type = LocationProgressType.EXCLUDED
                region.locations.append(location)
            self.multiworld.regions.append(region)

        victory = MVTLocation(self.player, "Victory", None, regions["Tower"])
        victory.place_locked_item(
            MVTItem("Victory", ItemClassification.progression, None, self.player)
        )
        regions["Tower"].locations.append(victory)

        player = self.player
        regions["Menu"].connect(
            regions["Cave"], rule=lambda state: state.has("Cave Key", player)
        )
        regions["Menu"].connect(
            regions["Vault"],
            rule=lambda state: state.has_all(("Left Half", "Right Half"), player),
        )
        regions["Menu"].connect(
            regions["Tower"], rule=lambda state: state.has("Lamp", player)
        )

    def create_items(self) -> None:
        location_count = len(LOCATION_NAME_TO_ID)
        self.multiworld.itempool += [self.create_item(name) for name in PROGRESSION]
        self.multiworld.itempool += [
            self.create_item(FILLER) for _ in range(location_count - len(PROGRESSION))
        ]

    def get_filler_item_name(self) -> str:
        return FILLER

    def set_rules(self) -> None:
        self.multiworld.completion_condition[self.player] = lambda state: state.has(
            "Victory", self.player
        )
