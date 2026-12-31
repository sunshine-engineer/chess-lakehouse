"""Differential tests against the original python-chess visitor."""

import io
import random
from unittest.mock import patch

import chess.pgn
import pytest

from chess_lakehouse.optimized import records


@pytest.mark.parametrize(
    "moves",
    [
        "1. e4 {book} e5 (1... c5) 2. Nf3 $1 Nc6",
        "1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5 4. O-O",
        "1. e4 a6 2. e5 d5 3. exd6",
        "1. f3 e5 2. g4 Qh4#",
        "1. e2e4 e7e5 2. Ng1f3",
        "1. -- --",
        "1. e5",
        "1. e4 e5 2. e4",
        "1. d4 d5 2. Nf3 Nf6 3. Nd2",
        "1. d4 d5 2. Nf3 Nf6 3. Nbd2",
    ],
)
def test_same_mainline_and_errors(moves):
    def read(visitor):
        return chess.pgn.read_game(io.StringIO(moves + " *"), Visitor=visitor)

    assert read(records.FilteredVisitor) == read(records.RecordVisitor)


def test_same_san_different_positions():
    visitor = records.FilteredVisitor()
    assert visitor.parse_san(chess.Board(), "Nf3").uci() == "g1f3"
    board = chess.Board("4k3/8/8/8/3N4/8/8/4K3 w - - 0 1")
    assert visitor.parse_san(board, "Nf3").uci() == "d4f3"
    board.set_piece_at(chess.G1, chess.Piece(chess.KNIGHT, chess.WHITE))
    with pytest.raises(chess.AmbiguousMoveError):
        visitor.parse_san(board, "Nf3")
    assert visitor.parse_san(board, "Ndf3").uci() == "d4f3"
    assert visitor.parse_san(board, "N1f3").uci() == "g1f3"
    board.clear_board()
    with pytest.raises(chess.IllegalMoveError):
        visitor.parse_san(board, "Nf3")


@pytest.mark.parametrize("policy", ["unknown", "reject"])
def test_complete_observations_match(policy):
    headers = """[Event "Test"]
[White "?"]
[Black "Bob"]
[UTCDate "2025.01.01"]
[Site "https://lichess.org/test0001"]
[Result "1-0"]
"""
    for extra, moves in [
        ('[FEN "4k3/P7/8/8/8/8/8/4K3 w - - 0 1"]', "1. a8=Q+"),
        ('[FEN "invalid"]', "1. e4"),
        ('[Variant "Atomic"]', "1. e4 e5"),
        ('[WhiteElo "9000"]', "1. e4 e5"),
        ("", "1. e4 e5 2. Ke2"),
        ("", "1. e4 e5 2. Ke3"),
    ]:
        frame = dict(record_number=1, pgn=f"{headers}{extra}\n\n{moves} 1-0")
        with patch.object(records, "FilteredVisitor", records.RecordVisitor):
            expected = records.parse_base(frame, "2025-01", policy)
        assert records.parse_base(frame, "2025-01", policy) == expected


def test_legal_moves_match_across_random_positions():
    rng = random.Random(42)
    visitor = records.FilteredVisitor()
    board = chess.Board()
    for _ in range(160):
        moves = list(board.legal_moves)
        if not moves:
            board.reset()
            continue
        for move in moves:
            san = board.san(move)
            assert visitor.parse_san(board, san) == board.parse_san(san) == move
        board.push(rng.choice(moves))
