# regex_to_nfa.py

from pyformlang.regular_expression import Regex


def regex_to_automaton(regex):

    r = Regex(regex)

    nfa = r.to_epsilon_nfa()
    dfa = nfa.to_deterministic().minimize()

    states = list(dfa.states)
    state_id = {s: i for i, s in enumerate(states)}

    transitions = []

    for (src, symbol, dst) in dfa._transition_function.get_edges():
        label = symbol.value
        transitions.append(
            (state_id[src], label, state_id[dst])
        )

    start = state_id[dfa.start_state]
    finals = set(state_id[s] for s in dfa.final_states)

    return transitions, start, finals, len(states)