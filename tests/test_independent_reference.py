"""Supervisor reference: scalar physics independent of engine utilities."""
import copy
import math
import pytest


def project():
    def station(sid, x, y, power):
        return {'id':sid,'name':sid,'x':x,'y':y,'z':8.,'enabled':True,'txPowerDbm':power,'feederLossDb':1.,
                'antenna':{'kind':'omni','gainDbi':2.,'azimuthDeg':0.,'downtiltDeg':0.,'hpbwHDeg':65.,'hpbwVDeg':30.,'maxAttenuationDb':30.}}
    return {'id':'tiny','name':'独立参考','schemaVersion':1,'revision':0,'createdAt':'2026-10-01T00:00:00Z','updatedAt':'2026-10-01T00:00:00Z',
            'scene':{'widthM':13.,'heightM':11.,'buildings':[],'stations':[station('b',1.,1.,20.),station('a',12.,10.,17.)],'candidates':[]},
            'radioConfig':{'frequencyHz':2.4e9,'bandwidthHz':20e6,'noiseFigureDb':7.,'receiverGainDbi':0.,'gridStepM':5.,'receiverHeightM':1.5,
            'rxThresholdDbm':-95.,'sinrThresholdDb':5.,'model':'free-space','pathLossExponent':2.7,'referenceDistanceM':1.}}


def test_vector_engine_matches_independent_scalar_grid():
    from backend.engine import simulate
    p = project()
    r = simulate(p)
    assert len(r['points']) == 9
    assert sum(v['areaM2'] for v in r['points']) == pytest.approx(143)
    expected_covered = 0.
    for point in r['points']:
        powers = []
        for station in p['scene']['stations']:
            distance = max(1., math.sqrt((point['xM']-station['x'])**2+(point['yM']-station['y'])**2+(point['zM']-station['z'])**2))
            loss = 32.44+20*math.log10(2400.)+20*math.log10(distance/1000.)
            rx = station['txPowerDbm']+2.-1.-loss
            powers.append((rx,station['id']))
        serving = sorted(powers,key=lambda s:(-s[0],s[1]))[0]
        noise = 10**((-174+10*math.log10(20e6)+7)/10)
        interference = sum(10**(v/10) for v,sid in powers if sid != serving[1])
        linear = 10**(serving[0]/10)/(noise+interference)
        sinr = 10*math.log10(linear)
        assert point['servingStationId'] == serving[1]
        assert point['rxDbm'] == pytest.approx(serving[0],abs=1e-10)
        assert point['sinrDb'] == pytest.approx(sinr,abs=1e-10)
        assert point['rateUpperBoundBps'] == pytest.approx(20e6*math.log2(1+linear),rel=1e-10)
        covered = serving[0] >= -95 and sinr >= 5
        assert point['covered'] == covered
        if covered: expected_covered += point['areaM2']
    assert r['stats']['coverageRatio'] == pytest.approx(expected_covered/143)


def test_hash_does_not_change_for_display_metadata_but_changes_for_physics():
    from backend.engine import input_hash, common_hash
    p = project()
    renamed = copy.deepcopy(p)
    renamed.update(name='另一个名称',revision=123,updatedAt='2026-10-01T11:00:00Z')
    renamed['scene']['stations'][0]['name'] = '重命名'
    assert input_hash(p) == input_hash(renamed)
    changed = copy.deepcopy(p)
    changed['scene']['stations'][0]['txPowerDbm'] += 3
    assert input_hash(p) != input_hash(changed)
    assert common_hash(p) == common_hash(changed)
    changed['radioConfig']['receiverHeightM'] = 5
    assert common_hash(p) != common_hash(changed)
