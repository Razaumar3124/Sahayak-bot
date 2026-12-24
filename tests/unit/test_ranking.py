from app.config import LEVEL_BONUS
from app.tools.toolset import _pick


def row(id, level, position, district=None):
    """A scheme found at `position` by both searches."""
    return {
        'id': id, 'government_level': level, 'implementing_district': district, 'english_name': f'Scheme {id}',
        'score': 2 / (60 + position),
    }


def order(rows, district='Pune', checks=None):
    return [best['id'] for best, _ in _pick(rows, checks or {}, district)]


def test_local_schemes_move_up_but_not_past_a_much_better_match():
    rows = [row(1, 'central', 1), row(2, 'central', 2), row(3, 'central', 3), row(4, 'zilla_parishad', 5, 'Pune')]
    assert order(rows) == [1, 4, 2, 3]
    assert order([row(1, 'central', 1), row(2, 'zilla_parishad', 9, 'Pune')]) == [1, 2]


def test_equal_relevance_follows_government_order():
    levels = ['central', 'state', 'mahamandal', 'zilla_parishad']
    assert order([row(number, level, 1) for number, level in enumerate(levels)]) == [3, 2, 1, 0]
    assert list(LEVEL_BONUS.values())[:4] == sorted(LEVEL_BONUS.values(), reverse=True)[:4]


def test_bonus_applies_before_the_list_is_cut():
    rows = [row(number, 'central', number) for number in range(1, 6)] + [row(6, 'zilla_parishad', 6, 'Pune')]
    assert 6 in order(rows) and 5 not in order(rows)


def test_no_district_bonus_until_the_district_is_known():
    rows = [row(1, 'central', 1), row(2, 'zilla_parishad', 2, 'Pune'), row(3, 'zilla_parishad', 3)]
    assert order(rows, district=None) == [1, 2, 3]


def test_ineligible_schemes_get_no_place():
    rows = [row(1, 'zilla_parishad', 1), row(2, 'central', 2)]
    assert order(rows, checks={1: {'status': 'not_eligible'}, 2: {'status': 'incomplete'}}) == [2]
