import re
from itertools import product

import pandas as pd
import pyagrum as gum
import pyagrum.causal as csl

def pulisci_output(l:str):
    l = l.replace("\n", "")
    l = l.replace("python", "")
    l = l.replace("`", "")
    l = re.sub(r"\(node ([1-9][0-9]?)\s*\)", "", l)
    return l

node_descr = nodes_descr = {
    "name": "description and values of the feature.",
    "GoodStudent": "with academic results or not. Values: True, False",
    "Age": "Values: Adolescent, Adult, Senior",
    "SocioEcon": "socio-economic status. Values: Prole, Middle, UpperMiddle, Wealthy",
    "RiskAversion": "Values: Psychopath, Adventurous, Normal, Cautious",
    "VehicleYear": "vehicle age. Values: Current, Older",
    "ThisCarDam": "damage to this car. Values: None, Mild, Moderate, Severe",
    "RuggedAuto": "ruggedness of the car. Values: EggShell, Football, Tank",
    "Accident": "severity of the accident. Values: None, Mild, Moderate, Severe",
    "MakeModel": "car's model. Values: SportsCar, Economy, FamilySedan, Luxury, SuperLuxury",
    "DrivQuality": "driving quality. Values: Poor, Normal, Excellent",
    "Mileage": "FiveThou, TwentyThou, FiftyThou, Domino",
    "Antilock": "True, False",
    "DrivingSkill": "SubStandard, Normal, Expert",
    "SeniorTrain": "seniority training. Values: True, False",
    "ThisCarCost": "osts for the insured car. Values: Thousand, TenThou, HundredThou, Million",
    "Theft": "True', 'False",
    "CarValue": "value of the car. Values: FiveThou, TenThou, TwentyThou, FiftyThou, Million",
    "HomeBase": "neighbourhood type. Values: Secure, City, Suburb, 'Rural",
    "AntiTheft": "anti-theft system. Values: True, False",
    "PropCost": "ratio of the cost for the two cars. Values: Thousand, TenThou, HundredThou, Million",
    "OtherCarCost": "Thousand, TenThou, HundredThou, Million",
    "OtherCar": "True, False",
    "MedCost": "Thousand, TenThou, HundredThou, Million",
    "Cushioning": "Poor, Fair, Good, Excellent",
    "Airbag": "True', 'False",
    "ILiCost": "inspection cost. Values: Thousand, TenThou, HundredThou, Million",
    "DrivHist": "driving history. Values: Zero, One, Many",
}

def complex_prob(df,grafo, y, yval, x, nox, j = None, jval = None, z = None, zval= None):
    ie = gum.LazyPropagation(grafo)
    labels = grafo.variable(x).labels()
    den = 0
    n2 = []
    ie.setEvidence({j: jval, z:zval})
    for i, o in enumerate(labels):
        if o in nox:
            tden = ie.posterior(x)[i]
            n2.append(tden)
            den = den + tden

    num = 0
    for i,p in enumerate(nox):
        n1 = df[(df[x] == p) & (df[j] == jval) & (df[z] == zval)][y][yval].values[0]
        tnum = n1*n2[i]
        num = num + tnum

    answ= num/den
    return answ

# la funzione può essere per una sola variabile e può essere chiamata due volte con due grafi diversi...
def g_bin(grafo, x, xval, nox):
    """Accorpa in ``0`` gli stati in ``nox`` e conserva ``xval`` come ``1``.

    Per ogni configurazione degli altri genitori di un figlio, la CPT dello
    stato accorpato è la miscela delle CPT originali pesata per
    ``P(X | altri genitori)``. Se quella condizione non ha probabilità positiva,
    il peso non è identificabile dal grafo e la trasformazione si arresta.
    """
    original_labels = list(grafo.variable(x).labels())
    if xval not in original_labels:
        raise ValueError(f"Valore {xval!r} non valido per la variabile {x!r}.")
    other_labels = [label for label in original_labels if label != xval]
    if set(nox) != set(other_labels):
        raise ValueError(f"nox deve contenere tutti e soli gli stati diversi da {xval!r}.")

    x_id = grafo.idFromName(x)
    child_names = [grafo.variable(node).name() for node in grafo.children(x_id)]
    parent_names = [grafo.variable(node).name() for node in grafo.parents(x_id)]

    new_bn = gum.BayesNet(grafo)
    new_bn.erase(x)
    new_bn.add(gum.LabelizedVariable(x, x, ["0", "1"]))
    for child in child_names:
        new_bn.addArc(x, child)
    for parent in parent_names:
        new_bn.addArc(parent, x)

    original_x_cpt = grafo.cpt(x)
    binary_x_cpt = new_bn.cpt(x)
    parent_state_lists = [list(grafo.variable(parent).labels()) for parent in parent_names]
    parent_configurations = product(*parent_state_lists) if parent_state_lists else [()]
    for states in parent_configurations:
        parent_values = dict(zip(parent_names, states))
        probability_one = float(original_x_cpt[{**parent_values, x: xval}])
        probability_zero = sum(
            float(original_x_cpt[{**parent_values, x: state}]) for state in other_labels
        )
        binary_x_cpt[{**parent_values, x: "0"}] = probability_zero
        binary_x_cpt[{**parent_values, x: "1"}] = probability_one

    inference = gum.LazyPropagation(grafo)
    for child in child_names:
        child_id = grafo.idFromName(child)
        child_parent_names = [
            grafo.variable(node).name() for node in grafo.parents(child_id)
        ]
        context_names = [parent for parent in child_parent_names if parent != x]
        context_state_lists = [
            list(grafo.variable(parent).labels()) for parent in context_names
        ]
        contexts = product(*context_state_lists) if context_state_lists else [()]
        original_child_cpt = grafo.cpt(child)
        binary_child_cpt = new_bn.cpt(child)
        child_labels = list(grafo.variable(child).labels())

        for states in contexts:
            context = dict(zip(context_names, states))
            inference.setEvidence(context)
            try:
                inference.makeInference()
            except gum.InvalidEvidence as exc:
                raise ValueError(
                    f"Configurazione dei genitori a probabilità nulla per {child!r}: {context!r}."
                ) from exc

            posterior_x = inference.posterior(x)
            probability_other = sum(
                float(posterior_x[original_labels.index(state)]) for state in other_labels
            )
            if probability_other <= 0.0:
                raise ValueError(
                    f"La miscela degli stati di {x!r} diversi da {xval!r} "
                    f"non è definita per {context!r}."
                )

            for child_value in child_labels:
                probability_zero = sum(
                    float(posterior_x[original_labels.index(state)])
                    * float(original_child_cpt[{**context, x: state, child: child_value}])
                    for state in other_labels
                ) / probability_other
                probability_one = float(
                    original_child_cpt[{**context, x: xval, child: child_value}]
                )
                binary_child_cpt[{**context, x: "0", child: child_value}] = probability_zero
                binary_child_cpt[{**context, x: "1", child: child_value}] = probability_one

    return new_bn



def cobound(y, yval, x, xval, data, graph):
    """Calcola i limiti controfattuali sui casi con ``x`` e ``y`` osservati."""
    if x == y:
        raise ValueError("La variabile di intervento e quella di esito devono essere distinte.")
    if x not in data.columns or y not in data.columns:
        raise ValueError(f"Il dataset deve contenere entrambe le colonne {x!r} e {y!r}.")

    y_vals = list(graph.variable(y).labels())
    x_vals = list(graph.variable(x).labels())
    if xval not in x_vals:
        raise ValueError(f"Valore {xval!r} non valido per la variabile {x!r}.")
    if yval not in y_vals:
        raise ValueError(f"Valore {yval!r} non valido per la variabile {y!r}.")

    observed = data.loc[:, [y, x]].dropna().copy()
    if observed.empty:
        raise ValueError(f"Nessun record completo per le variabili {x!r} e {y!r}.")

    copyx =  x_vals.copy()
    copyy = y_vals.copy()
    copyx.remove(xval)
    nox = copyx
    copyy.remove(yval)
    noy = copyy
    bingraph = g_bin(graph, x, xval, nox)
    bingraph = g_bin(bingraph, y, yval, noy)
    do_g = gum.BayesNet(bingraph)
    mod = csl.CausalModel(do_g)
    formula, imp, explanation = csl.causalImpact(mod, on=y, doing=x, values = {x: 1})
    PYx = float(imp[1])
    ny = observed[y].eq(yval).sum()
    Py = float(ny / len(observed))

    formula2, imp2 , explanation2 = csl.causalImpact(mod, on=y, doing=x, values = {x: 0})
    PYnox = float(imp2[1])
    low_B = max(0, PYx-PYnox, Py-PYnox, PYx-Py)

    ie = gum.LazyPropagation(bingraph)
    ie.makeInference()
    joint = ie.jointPosterior({x,y})   # Potential congiunto su X,Y
    p_xy = joint[{x: 1, y: 1}]
    p_noxy = joint[{x: 0, y: 0}]
    Pxny = joint[{x: 1,y: 0}]                                              #Pxny
    Pnxy = joint[{x:0, y: 1}]            #Pnxy

    upper_B = min(PYx, 1-PYnox, p_xy + p_noxy, PYx - PYnox + Pxny + Pnxy)
    model_py = float(p_xy + Pnxy)
    if low_B > upper_B:
        raise ValueError(
            "Limiti controfattuali incompatibili: "
            f"lower={low_B:.6f} > upper={upper_B:.6f}; "
            f"P({y}={yval!r}) nei casi completi={Py:.6f}, "
            f"P({y}={yval!r}) implicita nel BIF={model_py:.6f}. "
            "Dati e grafo non definiscono una distribuzione congiunta ammissibile."
        )

    answer = (
        f'The answer is between {round(low_B,4)} and {round(upper_B,4)} '
        f'(complete-case estimate: {len(observed)} records with observed '
        f'{x} and {y}; missingness mechanism is not adjusted).'
    )

    return answer