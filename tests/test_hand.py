"""HUSS detection on made-up wrist paths: uv run python -m unittest"""

import unittest

from huss_tracker import Hand

FPS = 30


def run(moves, threshold=4.0, start=0.0):
    """Feed a wrist path to a Hand and return the direction of each HUSS.

    moves: (sideways position to move to, seconds to get there) pairs, in
    shoulder widths. Staying put is a move to the same position.
    """
    hand, t, x, husses = Hand("Right", threshold), 0.0, start, []
    for target, seconds in moves:
        steps = max(1, round(seconds * FPS))
        for i in range(1, steps + 1):
            t += 1 / FPS
            hit = hand.update(t, x + (target - x) * i / steps, raised=True)
            if hit:
                husses.append(hit[1])
        x = target
    return husses


HOLD = 0.4  # a short pause


class HussTest(unittest.TestCase):
    def test_a_swipe_is_a_huss(self):
        self.assertEqual(run([(0, HOLD), (1.2, 0.2), (1.2, HOLD)]), [1])

    def test_going_back_into_place_is_not(self):
        self.assertEqual(run([(0, HOLD), (1.2, 0.2), (1.2, HOLD), (0, 0.2), (0, HOLD)]), [1])

    def test_going_straight_back_is_not(self):
        self.assertEqual(run([(0, HOLD), (1.2, 0.2), (0, 0.2), (0, HOLD)]), [1])

    def test_swipe_return_swipe_is_two(self):
        moves = [(0, HOLD), (1.2, 0.2), (0, 0.25), (0, HOLD), (1.2, 0.2), (0, 0.25), (0, HOLD)]
        self.assertEqual(run(moves), [1, 1])

    def test_quick_back_and_forth_counts_each_swipe_out(self):
        moves = [(0, HOLD)] + [(1.2, 0.18), (0, 0.18)] * 3 + [(0, HOLD)]
        self.assertEqual(run(moves), [1, 1, 1])

    def test_either_direction_works(self):
        moves = [(0, HOLD), (-1.2, 0.2), (-1.2, HOLD), (0, 0.2), (0, HOLD)]
        self.assertEqual(run(moves), [-1])

    def test_a_slow_move_is_not(self):
        self.assertEqual(run([(0, HOLD), (1.2, 0.8), (1.2, HOLD)]), [])

    def test_a_short_flick_is_not(self):
        self.assertEqual(run([(0, HOLD), (0.5, 0.08), (0.5, HOLD)]), [])

    def test_a_hand_that_never_comes_back_can_huss_the_other_way_later(self):
        moves = [(0, HOLD), (1.2, 0.2), (1.2, 2.5), (0, 0.2), (0, HOLD)]
        self.assertEqual(run(moves), [1, -1])


if __name__ == "__main__":
    unittest.main()
