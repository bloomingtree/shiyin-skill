from chordnet_ismir_naive import ChordNet,chord_limit,ChordNetCNN
from mir.nn.train import NetworkInterface
from extractors.cqt import CQTV2,SimpleChordToID
from mir import io,DataEntry
from extractors.xhmm_ismir import XHMMDecoder
import numpy as np
from io_new.chordlab_io import ChordLabIO
from settings import DEFAULT_SR,DEFAULT_HOP_LENGTH
import sys

MODEL_NAMES = ['joint_chord_net_ismir_naive_v1.0_reweight(0.0,10.0)_s%d.best' % i for i in range(5)]

# 模型缓存：避免每次调用都从磁盘加载 5 个模型
_cached_networks = None


def _get_networks():
    """获取缓存的 5 个 NetworkInterface 实例（首次调用时加载）"""
    global _cached_networks
    if _cached_networks is None:
        _cached_networks = []
        for model_name in MODEL_NAMES:
            net = NetworkInterface(ChordNet(None), model_name, load_checkpoint=False)
            print('Loaded & cached: %s' % model_name)
            _cached_networks.append(net)
    return _cached_networks


def chord_recognition(audio_path, lab_path, chord_dict_name='submission'):
    hmm = XHMMDecoder(template_file='data/%s_chord_list.txt' % chord_dict_name)
    entry = DataEntry()
    entry.prop.set('sr', DEFAULT_SR)
    entry.prop.set('hop_length', DEFAULT_HOP_LENGTH)
    entry.append_file(audio_path, io.MusicIO, 'music')
    entry.append_extractor(CQTV2, 'cqt')
    probs = []
    for net in _get_networks():
        probs.append(net.inference(entry.cqt))
    probs = [np.mean([p[i] for p in probs], axis=0) for i in range(len(probs[0]))]
    chordlab = hmm.decode_to_chordlab(entry, probs, False)
    entry.append_data(chordlab, ChordLabIO, 'chord')
    entry.save('chord', lab_path)
    return True


if __name__ == '__main__':
    if len(sys.argv) == 3:
        chord_recognition(sys.argv[1], sys.argv[2])
    elif len(sys.argv) == 4:
        chord_recognition(sys.argv[1], sys.argv[2], sys.argv[3])
    else:
        print('Usage: chord_recognition.py path_to_audio_file path_to_output_file [chord_dict=submission]')
        print('\tChord dict can be one of the following: full, ismir2017, submission, extended')
        exit(0)