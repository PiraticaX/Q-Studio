"""Independent mathematical checks: outputs are recomputed, not assumed from status."""
import numpy as np
import pytest
from qstudio_quantum.algorithms import LIBRARY, _feature_state, qml_dataset
from qstudio_quantum.simulator import final_statevector


def test_preserved_registry_and_nonempty_quantum_builders():
    expected = {'bell','ghz','teleportation','superdense','deutsch_jozsa','bernstein_vazirani','simon','grover','qft','qpe','shor15','vqe','qaoa','qml_classifier','weighted_qaoa','portfolio_optimization','h2_vqe','lih_vqe','quantum_kernel_classifier','quantum_autoencoder','simulated_annealing','classical_neural_network','esol_solubility','portfolio_nikkei225'}
    assert expected <= LIBRARY.keys()
    for aid,a in LIBRARY.items():
        if aid in {'esol_solubility','portfolio_nikkei225'}: continue  # external fixture provenance tested separately
        c=a.build({})
        assert a.analyse or a.variational or any(o.gate != 'measure' for o in c.operations)
        if a.meta()['execution_kind'] != 'classical': assert any(o.gate != 'measure' for o in c.operations), aid


def test_kernel_is_fidelity_psd_and_predictions_recompute():
    a=LIBRARY['quantum_kernel_classifier'];p={v.name:v.default for v in a.params};p['samples']=40
    r=a.variational(p);k=np.array(r['kernel_matrix']);x,y=qml_dataset(40,p['seed'],p['dataset']);split=30
    assert np.allclose(k,k.T) and np.allclose(k.diagonal(),1)
    assert np.linalg.eigvalsh(k).min() > -1e-9
    assert np.isclose(k[3,7],abs(np.vdot(_feature_state(x[3]),_feature_state(x[7])))**2)
    assert np.allclose(final_statevector(a.build(p),{}),_feature_state(x[0]))
    alpha=np.linalg.solve(k[:split,:split]+p['regularization']*np.eye(split),y[:split])
    assert np.array_equal(np.where(k[split:,:split]@alpha>=0,1,-1),r['predictions'])


@pytest.mark.parametrize('kind',['xor','circle','linear'])
def test_mlp_learns_nonlinear_data_and_saved_model_reproduces_predictions(kind):
    a=LIBRARY['classical_neural_network'];p={'dataset':kind,'samples':160,'epochs':1200,'seed':31,'learning_rate':.2}
    r=a.variational(p);x=np.array(r['test_features']);w=r['weights'];b=r['bias']
    probability=1/(1+np.exp(-(np.tanh(x@np.array(w['input_hidden'])+b['hidden'])@w['hidden_output']+b['output'])))
    assert np.allclose(probability,r['test_probabilities'])
    assert r['final']['loss'] < r['initial_loss']
    assert np.mean(np.where(probability>=.5,1,-1)==r['test_labels']) == r['final']['test_accuracy']
    assert r['final']['test_accuracy'] >= .8


def test_annealing_objective_schedule_best_and_reproducibility():
    a=LIBRARY['simulated_annealing'];p={v.name:v.default for v in a.params};r=a.variational(p)
    bits=r['best_bitstring'][::-1]
    score=sum(w for u,v,w in r['edges'] if bits[u]!=bits[v])
    assert score==r['best_cut']
    assert r['history'][0]['temperature']==p['initial_temperature']
    assert np.isclose(r['history'][-1]['temperature'],p['final_temperature'])
    assert np.all(np.diff([h['best_objective'] for h in r['history']])>=0)
    assert a.variational(p)==r
    with pytest.raises(ValueError): a.variational({**p,'final_temperature':5})


def test_autoencoder_trains_nontrivial_population_and_generalises_within_family():
    r=LIBRARY['quantum_autoencoder'].variational({'max_iterations':100})
    assert r['initial_trash_probability']>.1
    assert r['trash_probability']<1e-5
    assert r['held_out_trash_probability']<1e-5
