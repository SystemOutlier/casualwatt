from pathlib import Path
from typing import Optional

import pyagrum as gum
import pyagrum.causal as csl
from agent_framework._tools import tool

if __package__:
    from .funtions import node_descr
    from .inference import DEFAULT_GRAPH_PATH, counterfactual_inference, parse_feature_spec
else:
    from funtions import node_descr
    from inference import DEFAULT_GRAPH_PATH, counterfactual_inference, parse_feature_spec



@tool
def read_graph(path: Optional[str] = None):
    graph_path = Path(path) if path is not None else DEFAULT_GRAPH_PATH
    grafo = gum.loadBN(str(graph_path))
    archi = grafo.arcs()
    lista = ''
    for i in grafo.nodes():
        lista = lista + f', {i} {grafo.variable(i).name()}'
    arc = ''
    for a in archi:
        arc = arc + f'{a}'
    res = f'Nodi: {lista} \n Archi:{arc}'
    return res

@tool
def web_search(query:str) -> str:
    """Web search Agent"""
    from tavily import TavilyClient

    return TavilyClient.search(query, topic = 'general', include_domains=['https://europa.eu/youreurope/citizens/vehicles/insurance/validity/index_en.htm','https://www.moneygeek.com/insurance/auto/car-insurance-basics-101/','https://content.naic.org/article/what-you-should-know-about-auto-insurance-coverage','https://www.geico.com/living/how-does-car-insurance-work/'], language= 'en' )

@tool
def cau_inference(label: str, features: str, path: Optional[str] = None, name: Optional[str] = None, surname: Optional[str] = None, data_path: Optional[str] = None):
    if label in {'conterfactual', 'counterfactual'}:
        return counterfactual_inference(features, graph_path=path, data_path=data_path)

    graph_path = Path(path) if path is not None else DEFAULT_GRAPH_PATH
    grafo = gum.loadBN(str(graph_path))
    ie = gum.LazyPropagation(grafo)
    specification = parse_feature_spec(features)
    input_ = specification['input']
    output = specification['output']
    out = list(output.keys())[0]
    out_v = list(output.values())[0]

    if (label == 'backward_reasoning'):
        ie.setEvidence(input_)
        ie.makeInference()

        prob = ie.posterior(out)
        var = grafo.variable(out)

        for i, state in enumerate(var.labels()):
            if state == out_v:
                answer = f"The probability of {out} is {out_v} given the provided conditions is {round(prob[i],3)}"
            #print(state, prob[i])

    elif label == 'intervention':
        do_bn = gum.BayesNet(grafo)
        fdModele = csl.CausalModel(do_bn)
        out_vals = list(grafo.variable(out))  #possibili valori della variabile di output
        nout = len(out_vals)

        if len(input_.keys()) == 1:
            formula, impact, explanation = csl.causalImpact(fdModele, on=out, doing= list(input_.keys())[0], values= input_)
        elif len(input_.keys()) == 2:
            formula, impact, explanation = csl.causalImpact(fdModele, on=out, doing= list(input_.keys()), values= input_)

        if formula is None:
             answer = f"Non identifiable Query!\n Explanation: {explanation}"

        if out_v == 'Not necessary':
                answer = f"The probability of {out} given the current intervention is {round(impact,3)}"
        else:
            for i in range (0, nout):
                    if out_vals[i][1] == out_v:
                        answer = f"The probability of {out} equal to {out_vals[i][1]} given the current intervention is {round(impact[i],3)}"



    elif label == 'coherence':
        ie.addEvidence(list(input_.keys())[0], list(input_.values())[0])
        if list(input_.keys()) == 2:
            ie.addEvidence(list(input_.keys())[1], list(input_.values())[1])
        elif list(input_.keys()) == 3:
            ie.addEvidence(list(input_.keys())[2], list(input_.values())[2])
        try:
            ie.makeInference()
        except gum.InvalidEvidence as e:
            print("Evidences invalid:", e)
            compatible = False
        else:

            post_diag = ie.posterior(out)
            var = grafo.variable(out)
            for i, state in enumerate(var.labels()):
                if state == out_v:
                    prob = post_diag[i]

            THRESHOLD = 0.60
            compatible = (prob >= THRESHOLD)
            if compatible:
                answer = f"Evidences are compatible with a single {out} of {out_v} with a probability of {round(prob,2)}"
            else:
                answer = f"Evidences are NOT strongly compatible with a single {out} of {out_v} with a probability of {round(prob,2)}"

    elif label == 'influence':
        #qui al posto di fare calcoli, forse conviene di più ragionare sugli archi.
        last = list(input_.keys())[-1]
        archi = grafo.arcs()
        lista = ''
        for i in grafo.nodes():
            lista = lista + f', {i} {grafo.variable(i).name()}'
        arc = ''
        for a in archi:
            arc = arc + f'{a}'

        prompt = f'If a node has a fixed value the causal relation that goes from its parents nodes to its sons nodes is blocked (no more influence). If there is at least an indirect or direct path between the node under consideration and the one on which we want to understand the effects that doeas not contain the fixed nodes, the innfluence is still valid.'
        #prompt = f'In order to provide the best answer to this task you have to understand the relationships between {list(input_.keys())[0], list(input_.keys())[1], list(input_.keys())[2]} and the {out}. If all the path between the input feature that we are questioning {list(input_.keys())[2]} and the {out} are blocked betweeen the other input features, the result is that a miskate or a change in this variable does not influence the results. If the path exists, the answer is yes.'
        answer = f'Look at the grafo and understand the task following this instruction: {prompt}. The nodes are {lista} and the arc {arc}'

    return answer