import sys
from pathlib import Path

import matplotlib.pyplot as plt
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent.parent))

import year_cards


def test_card_is_story_sized_with_brand_bar_and_body():
    body = Image.new("RGB", (400, 200), (0, 200, 0))
    card = year_cards.render_card(
        "New Roads Atlas", 2026, subtitle="Where you rode for the first time",
        body=body, stats=[year_cards.Stat("42%", "new roads"), year_cards.Stat("1,234 km", "explored")],
        attribution="Map data © OpenStreetMap contributors",
    )
    assert card.size == (year_cards.WIDTH, year_cards.HEIGHT) == (1080, 1920)
    assert card.getpixel((10, 3)) == year_cards.ORANGE
    middle = ((year_cards.BODY_TOP + year_cards.STATS_TOP) // 2)
    assert card.getpixel((year_cards.WIDTH // 2, middle)) == (0, 200, 0)


def test_card_without_stats_gives_body_more_room():
    tall = Image.new("RGB", (100, 1000), (0, 0, 255))
    card = year_cards.render_card("Title", 2026, body=tall)
    assert card.getpixel((year_cards.WIDTH // 2, year_cards.STATS_TOP + 100)) == (0, 0, 255)


def test_figure_to_image_uses_dark_theme_and_requested_size():
    with year_cards.dark_style():
        fig, ax = plt.subplots(figsize=(4, 3), dpi=100)
        ax.plot([0, 1], [0, 1])
    image = year_cards.figure_to_image(fig, 800, 600)
    assert image.size == (800, 600)
    assert image.getpixel((2, 2)) == year_cards.BG
