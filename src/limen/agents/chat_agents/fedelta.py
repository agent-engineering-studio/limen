"""Il revisore: la spiegazione dell'AI è fedele ai dati da cui è nata?

Spostato in limen-agents (:mod:`limen_agents.chat.faithfulness`): il
controllo deterministico dei numeri e un secondo modello via Message
Batches, che scrive un verdetto e non tocca il testo. Qui restano i nomi con
cui Limen lo importa; i metodi e gli argomenti sono quelli della libreria
(``review``, ``verdicts``, ``max_wait_s``, ``poll_interval_s``).
"""

from __future__ import annotations

from limen_agents.chat.faithfulness import FaithfulnessReviewer, Review, Verdict, check_numbers

Giudizio = Verdict
Revisione = Review
RevisoreFedelta = FaithfulnessReviewer
controllo_numeri = check_numbers

__all__ = ["Giudizio", "Revisione", "RevisoreFedelta", "controllo_numeri"]
