#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MIDI Complete Tool - 完整版MIDI工具
整合分轨、合并功能，支持可滑动可视化

功能：
1. 分轨 - 9种智能分轨策略
2. 合并 - 2种合并方式（保留原文件速度）
3. 可视化 - 可滑动、可缩放的钢琴卷帘

依赖：mido, pretty_midi, numpy
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import os
import sys
import time
import threading
from pathlib import Path
from typing import List, Dict, Tuple, Optional
from dataclasses import dataclass, field
from enum import Enum
from collections import defaultdict
import numpy as np

# MIDI处理库
try:
    import mido
    from mido import MidiFile, MidiTrack, Message, MetaMessage, merge_tracks
    HAS_MIDO = True
except ImportError:
    HAS_MIDO = False
    print("警告: 未安装mido库，合并功能将不可用")

try:
    import pretty_midi as pm
    HAS_PRETTY_MIDI = True
except ImportError:
    HAS_PRETTY_MIDI = False
    pm = None
    print("警告: 未安装pretty_midi库，分轨功能将不可用")


# ============== 分轨核心模块 ==============

class SeparationStrategy(Enum):
    """分轨策略"""
    SMART = "smart"
    BY_PITCH_RANGE = "pitch_range"
    BY_VELOCITY = "velocity"
    BY_DENSITY = "density"
    BY_CHORD_MELODY = "chord_melody"
    BY_CHANNEL = "channel"
    BY_CLUSTERING = "clustering"
    BY_PROGRAM = "program"
    BY_VOICE = "voice"


@dataclass
class NoteFeature:
    """音符特征"""
    pitch: int
    velocity: int
    start: float
    end: float
    duration: float
    channel: int
    program: int
    instrument_name: str = ""
    
    def to_vector(self) -> np.ndarray:
        return np.array([self.pitch, self.velocity, self.duration, self.start])


@dataclass
class SeparationConfig:
    """分轨配置"""
    strategy: SeparationStrategy = SeparationStrategy.SMART
    pitch_ranges: List[Tuple[int, int]] = field(default_factory=lambda: [
        (0, 48), (48, 72), (72, 128)
    ])
    velocity_threshold: int = 64
    density_window: float = 2.0
    density_threshold: float = 4.0
    chord_time_tolerance: float = 0.05
    n_clusters: int = 4
    feature_weights: Dict[str, float] = field(default_factory=lambda: {
        'pitch': 1.0, 'velocity': 0.5, 'duration': 0.5, 'timing': 0.8
    })
    max_voices: int = 4


class MIDITrackSeparator:
    """MIDI分轨器"""
    
    def __init__(self, config: Optional[SeparationConfig] = None):
        self.config = config or SeparationConfig()
        self._setup_strategies()
    
    def _setup_strategies(self):
        self.strategies = {
            SeparationStrategy.BY_PITCH_RANGE: self._separate_by_pitch_range,
            SeparationStrategy.BY_VELOCITY: self._separate_by_velocity,
            SeparationStrategy.BY_DENSITY: self._separate_by_density,
            SeparationStrategy.BY_CHORD_MELODY: self._separate_chord_melody,
            SeparationStrategy.BY_CHANNEL: self._separate_by_channel,
            SeparationStrategy.BY_CLUSTERING: self._separate_by_clustering,
            SeparationStrategy.BY_PROGRAM: self._separate_by_program,
            SeparationStrategy.BY_VOICE: self._separate_by_voice,
            SeparationStrategy.SMART: self._smart_separate,
        }
    
    def separate(self, midi_data) -> Dict[str, any]:
        if not HAS_PRETTY_MIDI or pm is None:
            raise ImportError("需要安装pretty_midi库")
        
        strategy_func = self.strategies.get(self.config.strategy)
        if not strategy_func:
            raise ValueError(f"未知策略: {self.config.strategy}")
        return strategy_func(midi_data)
    
    def extract_features(self, midi_data) -> List[NoteFeature]:
        features = []
        for instrument in midi_data.instruments:
            for note in instrument.notes:
                feature = NoteFeature(
                    pitch=note.pitch,
                    velocity=note.velocity,
                    start=note.start,
                    end=note.end,
                    duration=note.end - note.start,
                    channel=instrument.program if not instrument.is_drum else 9,
                    program=instrument.program,
                    instrument_name=instrument.name
                )
                features.append(feature)
        return sorted(features, key=lambda x: x.start)
    
    def _create_midi_from_features(self, features, original_midi, name=""):
        new_midi = pm.PrettyMIDI(resolution=original_midi.resolution)
        
        if not features:
            return new_midi
        
        program_groups = defaultdict(list)
        for feat in features:
            program_groups[feat.program].append(feat)
        
        for program, feats in program_groups.items():
            instrument = pm.Instrument(program=program, name=name)
            for feat in feats:
                note = pm.Note(
                    velocity=feat.velocity,
                    pitch=feat.pitch,
                    start=feat.start,
                    end=feat.end
                )
                instrument.notes.append(note)
            new_midi.instruments.append(instrument)
        
        new_midi.time_signature_changes = original_midi.time_signature_changes
        return new_midi
    
    def _separate_by_pitch_range(self, midi_data):
        features = self.extract_features(midi_data)
        result = {}
        range_names = ['Bass', 'Mid', 'High', 'Extra']
        
        for i, (low, high) in enumerate(self.config.pitch_ranges):
            track_features = [f for f in features if low <= f.pitch < high]
            if track_features:
                name = range_names[min(i, len(range_names)-1)]
                result[f"{name}_{low}-{high}"] = self._create_midi_from_features(
                    track_features, midi_data, name
                )
        return result
    
    def _separate_by_velocity(self, midi_data):
        features = self.extract_features(midi_data)
        result = {}
        threshold = self.config.velocity_threshold
        
        soft = [f for f in features if f.velocity < threshold]
        loud = [f for f in features if f.velocity >= threshold]
        
        if soft:
            result["Soft"] = self._create_midi_from_features(soft, midi_data, "Soft")
        if loud:
            result["Loud"] = self._create_midi_from_features(loud, midi_data, "Loud")
        return result
    
    def _separate_by_density(self, midi_data):
        features = self.extract_features(midi_data)
        if not features:
            return {}
        
        duration = max(f.end for f in features)
        window = self.config.density_window
        threshold = self.config.density_threshold
        
        dense, sparse = [], []
        for feat in features:
            ws = max(0, feat.start - window/2)
            we = min(duration, feat.start + window/2)
            count = sum(1 for f in features if ws <= f.start < we)
            density = count / window
            
            if density >= threshold:
                dense.append(feat)
            else:
                sparse.append(feat)
        
        result = {}
        if dense:
            result["Dense"] = self._create_midi_from_features(dense, midi_data, "Dense")
        if sparse:
            result["Sparse"] = self._create_midi_from_features(sparse, midi_data, "Sparse")
        return result
    
    def _separate_chord_melody(self, midi_data):
        features = self.extract_features(midi_data)
        if not features:
            return {}
        
        tolerance = self.config.chord_time_tolerance
        time_groups = defaultdict(list)
        
        for feat in features:
            qt = round(feat.start / tolerance) * tolerance
            time_groups[qt].append(feat)
        
        chord, melody = [], []
        for time, group in time_groups.items():
            if len(group) >= 3:
                chord.extend(group)
            elif len(group) == 1:
                melody.extend(group)
            else:
                avg_pitch = sum(f.pitch for f in group) / len(group)
                if avg_pitch > 60:
                    melody.extend(group)
                else:
                    chord.extend(group)
        
        result = {}
        if chord:
            result["Chords"] = self._create_midi_from_features(chord, midi_data, "Chords")
        if melody:
            result["Melody"] = self._create_midi_from_features(melody, midi_data, "Melody")
        return result
    
    def _separate_by_channel(self, midi_data):
        result = {}
        for i, instrument in enumerate(midi_data.instruments):
            if instrument.notes:
                new_midi = pm.PrettyMIDI(resolution=midi_data.resolution)
                new_midi.instruments.append(instrument)
                new_midi.time_signature_changes = midi_data.time_signature_changes
                name = f"Channel_{i}"
                if instrument.name:
                    name = f"{name}_{instrument.name}"
                result[name] = new_midi
        return result
    
    def _separate_by_clustering(self, midi_data):
        features = self.extract_features(midi_data)
        if not features or len(features) < self.config.n_clusters:
            return {"All": self._create_midi_from_features(features, midi_data, "All")}
        
        vectors = np.array([f.to_vector() for f in features])
        mean = np.mean(vectors, axis=0)
        std = np.std(vectors, axis=0) + 1e-8
        normalized = (vectors - mean) / std
        
        weights = [
            self.config.feature_weights.get('pitch', 1.0),
            self.config.feature_weights.get('velocity', 0.5),
            self.config.feature_weights.get('duration', 0.5),
            self.config.feature_weights.get('timing', 0.8)
        ]
        weighted = normalized * np.array(weights)
        
        centroids = self._kmeans_plus_plus(weighted, self.config.n_clusters)
        labels = self._assign_clusters(weighted, centroids)
        
        result = {}
        for cluster_id in range(self.config.n_clusters):
            cluster_features = [f for f, label in zip(features, labels) if label == cluster_id]
            if cluster_features:
                avg_pitch = np.mean([f.pitch for f in cluster_features])
                avg_vel = np.mean([f.velocity for f in cluster_features])
                
                if avg_pitch < 48:
                    name = f"Cluster_{cluster_id}_Bass"
                elif avg_pitch > 72:
                    name = f"Cluster_{cluster_id}_High"
                elif avg_vel > 80:
                    name = f"Cluster_{cluster_id}_Accent"
                else:
                    name = f"Cluster_{cluster_id}_Mid"
                
                result[name] = self._create_midi_from_features(cluster_features, midi_data, name)
        return result
    
    def _separate_by_program(self, midi_data):
        result = {}
        for instrument in midi_data.instruments:
            if not instrument.notes:
                continue
            
            new_midi = pm.PrettyMIDI(resolution=midi_data.resolution)
            new_midi.instruments.append(instrument)
            new_midi.time_signature_changes = midi_data.time_signature_changes
            
            try:
                program_name = pm.program_to_instrument_name(instrument.program)
            except:
                program_name = f"Prog_{instrument.program}"
            
            name = program_name
            if instrument.name:
                name = f"{name}_{instrument.name}"
            result[name] = new_midi
        return result
    
    def _separate_by_voice(self, midi_data):
        features = self.extract_features(midi_data)
        if not features:
            return {}
        
        features.sort(key=lambda x: x.pitch)
        voices = self._detect_voices_by_overlap(features)
        
        if len(features) < 20:
            voices = self._simple_pitch_split(features)
        
        result = {}
        voice_names = ['Soprano', 'Alto', 'Tenor', 'Bass']
        
        for i, voice_notes in enumerate(voices):
            if voice_notes:
                name = voice_names[min(i, len(voice_names)-1)]
                result[name] = self._create_midi_from_features(voice_notes, midi_data, name)
        return result
    
    def _smart_separate(self, midi_data):
        stats = self.analyze_midi(midi_data)
        
        if "error" in stats:
            return {}
        
        note_count = stats["note_count"]
        pitch_range = stats["pitch"]["range"]
        density = stats["density"]["mean"]
        instrument_count = len(midi_data.instruments)
        
        if note_count < 50:
            return self._separate_by_pitch_range(midi_data)
        elif pitch_range > 48 and note_count > 100:
            return self._separate_by_voice(midi_data)
        elif density > 8:
            return self._separate_chord_melody(midi_data)
        elif instrument_count > 4:
            return self._separate_by_program(midi_data)
        else:
            return self._separate_by_clustering(midi_data)
    
    def _detect_voices_by_overlap(self, features):
        if not features:
            return []
        
        time_sorted = sorted(features, key=lambda x: x.start)
        voices = [[] for _ in range(self.config.max_voices)]
        
        for note in time_sorted:
            best_voice, best_score = -1, float('inf')
            
            for i, voice in enumerate(voices):
                conflict = any(n.start < note.end and note.start < n.end for n in voice[-5:])
                
                if not conflict:
                    if voice:
                        avg_pitch = np.mean([n.pitch for n in voice[-5:]])
                        score = abs(note.pitch - avg_pitch)
                    else:
                        score = 0
                    
                    if score < best_score:
                        best_score = score
                        best_voice = i
            
            if best_voice >= 0:
                voices[best_voice].append(note)
            else:
                voices[0].append(note)
        
        return [v for v in voices if v]
    
    def _simple_pitch_split(self, features):
        if not features:
            return []
        
        pitches = [f.pitch for f in features]
        min_pitch, max_pitch = min(pitches), max(pitches)
        pitch_range = max_pitch - min_pitch
        
        if pitch_range < 24:
            threshold = (min_pitch + max_pitch) / 2
            high = [f for f in features if f.pitch >= threshold]
            low = [f for f in features if f.pitch < threshold]
            return [high, low] if high and low else [features]
        else:
            step = pitch_range / 4
            voices = []
            for i in range(4):
                low = min_pitch + i * step
                high = min_pitch + (i + 1) * step
                voice = [f for f in features if low <= f.pitch < high]
                if voice:
                    voices.append(voice)
            return voices if voices else [features]
    
    def _kmeans_plus_plus(self, data, k):
        n_samples, n_features = data.shape
        centroids = np.zeros((k, n_features))
        centroids[0] = data[np.random.randint(n_samples)]
        
        for i in range(1, k):
            distances = np.array([
                min(np.linalg.norm(point - c) for c in centroids[:i])
                for point in data
            ])
            probabilities = distances ** 2 / np.sum(distances ** 2)
            next_idx = np.random.choice(n_samples, p=probabilities)
            centroids[i] = data[next_idx]
        
        return centroids
    
    def _assign_clusters(self, data, centroids):
        labels = np.zeros(len(data), dtype=int)
        
        for _ in range(20):
            new_labels = np.array([
                np.argmin([np.linalg.norm(point - c) for c in centroids])
                for point in data
            ])
            
            if np.array_equal(labels, new_labels):
                break
            
            labels = new_labels
            
            for i in range(len(centroids)):
                cluster_points = data[labels == i]
                if len(cluster_points) > 0:
                    centroids[i] = np.mean(cluster_points, axis=0)
        
        return labels
    
    def analyze_midi(self, midi_data) -> Dict:
        features = self.extract_features(midi_data)
        
        if not features:
            return {"error": "No notes found"}
        
        pitches = [f.pitch for f in features]
        velocities = [f.velocity for f in features]
        durations = [f.duration for f in features]
        
        times = np.arange(0, max(f.end for f in features), 1.0)
        densities = []
        for t in times[:60]:
            count = sum(1 for f in features if f.start <= t < f.end)
            densities.append(count)
        
        return {
            "note_count": len(features),
            "duration": max(f.end for f in features),
            "pitch": {
                "min": min(pitches),
                "max": max(pitches),
                "mean": float(np.mean(pitches)),
                "std": float(np.std(pitches)),
                "range": max(pitches) - min(pitches)
            },
            "velocity": {
                "min": min(velocities),
                "max": max(velocities),
                "mean": float(np.mean(velocities)),
                "std": float(np.std(velocities))
            },
            "duration_stats": {
                "min": min(durations),
                "max": max(durations),
                "mean": float(np.mean(durations)),
                "std": float(np.std(durations))
            },
            "density": {
                "mean": float(np.mean(densities)),
                "max": max(densities) if densities else 0
            }
        }


def separate_midi_file(input_path, output_dir, strategy, config=None):
    if not HAS_PRETTY_MIDI or pm is None:
        raise ImportError("需要安装pretty_midi库")
    
    midi_data = pm.PrettyMIDI(input_path)
    
    if config is None:
        config = SeparationConfig(strategy=strategy)
    else:
        config.strategy = strategy
    
    separator = MIDITrackSeparator(config)
    separated = separator.separate(midi_data)
    
    output_files = []
    base_name = os.path.splitext(os.path.basename(input_path))[0]
    os.makedirs(output_dir, exist_ok=True)
    
    for track_name, track_midi in separated.items():
        safe_name = "".join(c for c in track_name if c.isalnum() or c in "-_")
        output_path = os.path.join(output_dir, f"{base_name}_{safe_name}.mid")
        track_midi.write(output_path)
        output_files.append(output_path)
    
    return output_files


# ============== 合并核心模块 ==============

class MIDIMerger:
    """MIDI合并器 - 保留原文件速度"""
    
    def __init__(self):
        self.ticks_per_beat = 480
        self.tempo = 500000
    
    def get_midi_info(self, filepath):
        try:
            midi = MidiFile(filepath)
            note_count = 0
            duration_ticks = 0
            tempo = None
            
            for track in midi.tracks:
                track_ticks = 0
                for msg in track:
                    track_ticks += getattr(msg, 'time', 0)
                    if msg.type == 'note_on' and getattr(msg, 'velocity', 0) > 0:
                        note_count += 1
                    if msg.type == 'set_tempo' and tempo is None:
                        tempo = msg.tempo
                duration_ticks = max(duration_ticks, track_ticks)
            
            if tempo is None:
                tempo = 500000
            
            seconds = mido.tick2second(duration_ticks, midi.ticks_per_beat, tempo)
            bpm = int(60000000 / tempo)
            
            return {
                'tracks': len(midi.tracks),
                'ticks_per_beat': midi.ticks_per_beat,
                'duration_seconds': round(seconds, 2),
                'note_count': note_count,
                'tempo': tempo,
                'bpm': bpm
            }
        except Exception as e:
            return {'error': str(e)}
    
    def extend_tracks(self, midi_files, output_file, progress_callback=None):
        try:
            first_midi = MidiFile(midi_files[0])
            base_ticks_per_beat = first_midi.ticks_per_beat
            
            base_tempo = self.tempo
            for track in first_midi.tracks:
                for msg in track:
                    if msg.type == 'set_tempo':
                        base_tempo = msg.tempo
                        break
                if base_tempo != self.tempo:
                    break
            
            output_midi = MidiFile(type=0, ticks_per_beat=base_ticks_per_beat)
            output_track = MidiTrack()
            output_midi.tracks.append(output_track)
            
            output_track.append(MetaMessage('track_name', name='Extended', time=0))
            output_track.append(MetaMessage('set_tempo', tempo=base_tempo, time=0))
            
            current_time = 0
            
            for i, filepath in enumerate(midi_files):
                if progress_callback:
                    progress_callback(i + 1, len(midi_files), f"处理: {os.path.basename(filepath)}")
                
                if not os.path.exists(filepath):
                    continue
                
                midi = MidiFile(filepath)
                merged_track = merge_tracks(midi.tracks)
                
                file_duration_ticks = sum(msg.time for msg in merged_track)
                if midi.ticks_per_beat != base_ticks_per_beat:
                    file_duration_ticks = int(file_duration_ticks * base_ticks_per_beat / midi.ticks_per_beat)
                
                if i > 0:
                    gap = base_ticks_per_beat * 2
                    current_time += gap
                
                first_msg_added = False
                for msg in merged_track:
                    if msg.type == 'end_of_track':
                        continue
                    if msg.type in ['set_tempo', 'time_signature', 'key_signature']:
                        continue
                    
                    new_msg = msg.copy()
                    
                    if midi.ticks_per_beat != base_ticks_per_beat:
                        new_msg.time = int(msg.time * base_ticks_per_beat / midi.ticks_per_beat)
                    
                    if i == 0 and not first_msg_added:
                        new_msg.time = 0
                        first_msg_added = True
                    elif not first_msg_added:
                        new_msg.time = current_time
                        first_msg_added = True
                    
                    output_track.append(new_msg)
                
                if i < len(midi_files) - 1:
                    current_time += file_duration_ticks
            
            output_track.append(MetaMessage('end_of_track', time=0))
            output_midi.save(output_file)
            
            if progress_callback:
                progress_callback(len(midi_files), len(midi_files), "完成!")
            
            return True
            
        except Exception as e:
            print(f"扩展轨道合并错误: {e}")
            import traceback
            traceback.print_exc()
            if progress_callback:
                progress_callback(0, 100, f"错误: {str(e)}")
            return False
    
    def add_tracks(self, midi_files, output_file, progress_callback=None):
        try:
            first_midi = MidiFile(midi_files[0])
            base_ticks_per_beat = first_midi.ticks_per_beat
            
            base_tempo = self.tempo
            for track in first_midi.tracks:
                for msg in track:
                    if msg.type == 'set_tempo':
                        base_tempo = msg.tempo
                        break
                if base_tempo != self.tempo:
                    break
            
            output_midi = MidiFile(type=1, ticks_per_beat=base_ticks_per_beat)
            
            master_track = MidiTrack()
            master_track.append(MetaMessage('track_name', name='Master Track', time=0))
            master_track.append(MetaMessage('set_tempo', tempo=base_tempo, time=0))
            master_track.append(MetaMessage('time_signature', 
                                           numerator=4, denominator=4, 
                                           clocks_per_click=24,
                                           notated_32nd_notes_per_beat=8, time=0))
            output_midi.tracks.append(master_track)
            
            for i, filepath in enumerate(midi_files):
                if progress_callback:
                    progress_callback(i + 1, len(midi_files), f"处理: {os.path.basename(filepath)}")
                
                if not os.path.exists(filepath):
                    continue
                
                midi = MidiFile(filepath)
                
                new_track = MidiTrack()
                track_name = os.path.splitext(os.path.basename(filepath))[0]
                safe_name = ''.join(c if ord(c) < 128 else '_' for c in track_name)
                new_track.append(MetaMessage('track_name', 
                                            name=f'Track_{i+1}_{safe_name}', time=0))
                
                merged = merge_tracks(midi.tracks)
                
                for msg in merged:
                    if msg.type in ['track_name', 'set_tempo', 'time_signature', 
                                   'key_signature', 'end_of_track']:
                        continue
                    
                    new_msg = msg.copy()
                    
                    if midi.ticks_per_beat != base_ticks_per_beat:
                        new_msg.time = int(msg.time * base_ticks_per_beat / midi.ticks_per_beat)
                    
                    if hasattr(new_msg, 'channel'):
                        new_msg.channel = (new_msg.channel + i * 2) % 16
                    
                    new_track.append(new_msg)
                
                new_track.append(MetaMessage('end_of_track', time=0))
                output_midi.tracks.append(new_track)
            
            master_track.append(MetaMessage('end_of_track', time=0))
            output_midi.save(output_file)
            
            if progress_callback:
                progress_callback(len(midi_files), len(midi_files), "完成!")
            
            return True
            
        except Exception as e:
            print(f"添加轨道合并错误: {e}")
            import traceback
            traceback.print_exc()
            if progress_callback:
                progress_callback(0, 100, f"错误: {str(e)}")
            return False


# ============== MIDI播放器 ==============

class MIDIPlayer:
    """MIDI播放器 - 支持播放、暂停、停止"""
    
    def __init__(self):
        self.is_playing = False
        self.is_paused = False
        self.current_file = None
        self.play_thread = None
        self.pause_event = threading.Event()
        self.stop_event = threading.Event()
        self.position = 0  # 当前播放位置（秒）
        self.total_duration = 0
        self.callback = None
        
    def load(self, filepath: str) -> bool:
        """加载MIDI文件"""
        try:
            if not HAS_PRETTY_MIDI or pm is None:
                return False
            
            midi = pm.PrettyMIDI(filepath)
            self.total_duration = midi.get_end_time()
            self.current_file = filepath
            self.position = 0
            return True
        except Exception as e:
            print(f"加载MIDI文件失败: {e}")
            return False
    
    def play(self, callback=None):
        """开始播放"""
        if not self.current_file:
            return False
        
        if self.is_paused:
            # 继续播放
            self.pause_event.set()
            self.is_paused = False
            self.is_playing = True
            return True
        
        if self.is_playing:
            return True
        
        self.is_playing = True
        self.is_paused = False
        self.stop_event.clear()
        self.pause_event.set()
        self.callback = callback
        
        # 在新线程中播放
        self.play_thread = threading.Thread(target=self._play_loop, daemon=True)
        self.play_thread.start()
        return True
    
    def _play_loop(self):
        """播放循环"""
        try:
            import pygame
        except ImportError:
            print("需要安装pygame库来播放MIDI: pip install pygame")
            self.is_playing = False
            return
        
        try:
            pygame.mixer.init()
            pygame.mixer.music.load(self.current_file)
            pygame.mixer.music.play(start=self.position)
            
            start_time = time.time() - self.position
            
            while self.is_playing:
                # 检查是否暂停
                if not self.pause_event.is_set():
                    time.sleep(0.1)
                    continue
                
                # 检查是否停止
                if self.stop_event.is_set():
                    break
                
                # 更新播放位置
                if pygame.mixer.music.get_busy():
                    self.position = time.time() - start_time
                    if self.callback:
                        self.callback(self.position, self.total_duration)
                else:
                    # 播放结束
                    if self.position >= self.total_duration - 0.5:
                        self.position = 0
                        self.is_playing = False
                        if self.callback:
                            self.callback(0, self.total_duration)
                        break
                
                time.sleep(0.1)
            
            pygame.mixer.music.stop()
            pygame.mixer.quit()
            
        except Exception as e:
            print(f"播放错误: {e}")
            self.is_playing = False
    
    def pause(self):
        """暂停播放"""
        if self.is_playing and not self.is_paused:
            self.pause_event.clear()
            self.is_paused = True
            try:
                import pygame
                pygame.mixer.music.pause()
            except:
                pass
    
    def resume(self):
        """恢复播放"""
        if self.is_paused:
            self.pause_event.set()
            self.is_paused = False
            try:
                import pygame
                pygame.mixer.music.unpause()
            except:
                pass
    
    def stop(self):
        """停止播放"""
        self.stop_event.set()
        self.is_playing = False
        self.is_paused = False
        self.position = 0
        try:
            import pygame
            pygame.mixer.music.stop()
        except:
            pass
    
    def seek(self, position: float):
        """跳转到指定位置"""
        self.position = max(0, min(position, self.total_duration))
        if self.is_playing:
            # 重新加载并跳转到新位置
            try:
                import pygame
                pygame.mixer.music.stop()
                pygame.mixer.music.play(start=self.position)
            except:
                pass
    
    def get_position(self) -> float:
        """获取当前播放位置"""
        return self.position
    
    def get_duration(self) -> float:
        """获取总时长"""
        return self.total_duration


# ============== 可视化组件 ==============

class ScrollablePianoRoll(tk.Canvas):
    """可滑动、可缩放的钢琴卷帘可视化组件"""
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        self.configure(bg='#1a1a2e', highlightthickness=0)
        
        # 数据
        self.notes = []
        self.duration = 0
        self.min_pitch = 0
        self.max_pitch = 127
        
        # 视口参数
        self.view_start = 0
        self.view_duration = 10
        self.zoom_x = 1.0
        self.zoom_y = 1.0
        self.pixels_per_second = 50
        self.key_height = 12
        
        # 颜色配置
        self.colors = {
            'white_key': '#2d2d44',
            'black_key': '#1a1a2e',
            'grid': '#3d3d5c',
            'note_high': '#4CAF50',
            'note_mid': '#2196F3', 
            'note_low': '#FF9800',
            'note_faint': '#9E9E9E',
            'playhead': '#FF5722',
            'text': '#cccccc'
        }
        
        # 绑定事件
        self.bind('<Configure>', self._on_resize)
        self.bind('<MouseWheel>', self._on_mousewheel)
        self.bind('<Button-4>', self._on_mousewheel)  # Linux
        self.bind('<Button-5>', self._on_mousewheel)  # Linux
        self.bind('<B1-Motion>', self._on_drag)
        self.bind('<Button-1>', self._on_click)
        
        self.drag_start_x = 0
        self.drag_start_view = 0
        
    def set_data(self, features, duration, min_pitch, max_pitch):
        """设置数据"""
        self.notes = features if features else []
        self.duration = duration if duration > 0 else 1
        self.min_pitch = min_pitch if min_pitch is not None else 0
        self.max_pitch = max_pitch if max_pitch is not None else 127
        
        # 自动调整视口
        self.view_duration = min(duration * 1.2, 60) if duration > 0 else 10
        self.view_start = 0
        
        self._draw()
    
    def _on_resize(self, event):
        self._draw()
    
    def _on_mousewheel(self, event):
        """处理鼠标滚轮 - 缩放"""
        if event.num == 4 or event.delta > 0:
            self.zoom_x *= 1.1
        elif event.num == 5 or event.delta < 0:
            self.zoom_x /= 1.1
        
        self.zoom_x = max(0.1, min(self.zoom_x, 10.0))
        self._draw()
    
    def _on_click(self, event):
        self.drag_start_x = event.x
        self.drag_start_view = self.view_start
    
    def _on_drag(self, event):
        """处理拖动 - 滚动"""
        dx = event.x - self.drag_start_x
        time_shift = dx / (self.pixels_per_second * self.zoom_x)
        self.view_start = self.drag_start_view - time_shift
        self.view_start = max(0, min(self.view_start, self.duration - self.view_duration / 2))
        self._draw()
    
    def scroll_to(self, time_pos):
        """滚动到指定时间位置"""
        self.view_start = max(0, time_pos - self.view_duration / 2)
        self._draw()
    
    def zoom_in(self):
        self.zoom_x *= 1.2
        self._draw()
    
    def zoom_out(self):
        self.zoom_x /= 1.2
        self.zoom_x = max(0.1, self.zoom_x)
        self._draw()
    
    def reset_view(self):
        self.zoom_x = 1.0
        self.view_start = 0
        self.view_duration = min(self.duration * 1.2, 60) if self.duration > 0 else 10
        self._draw()
    
    def _draw(self):
        """绘制钢琴卷帘"""
        self.delete("all")
        
        width = self.winfo_width()
        height = self.winfo_height()
        
        if width < 10 or height < 10:
            return
        
        # 计算显示范围
        pitch_range = max(1, self.max_pitch - self.min_pitch)
        
        # 绘制钢琴键盘背景
        key_width = 60
        roll_width = width - key_width
        
        for pitch in range(self.min_pitch, self.max_pitch + 1):
            y = height - ((pitch - self.min_pitch) / pitch_range) * (height - 30) - 15
            y_next = height - ((pitch + 1 - self.min_pitch) / pitch_range) * (height - 30) - 15
            key_height = y - y_next
            
            # 判断黑白键
            note_in_octave = pitch % 12
            is_black = note_in_octave in [1, 3, 6, 8, 10]
            
            color = self.colors['black_key'] if is_black else self.colors['white_key']
            self.create_rectangle(0, y_next, key_width, y, fill=color, outline='#3d3d5c')
            
            # 绘制音名
            if pitch % 12 == 0 or pitch == self.min_pitch or pitch == self.max_pitch:
                note_names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
                label = f"{note_names[note_in_octave]}{pitch // 12 - 1}"
                self.create_text(key_width - 25, (y + y_next) / 2, text=label, 
                               fill=self.colors['text'], font=('Consolas', 8), anchor='w')
        
        # 绘制网格
        time_step = 1.0
        if self.zoom_x < 0.3:
            time_step = 5.0
        elif self.zoom_x < 0.6:
            time_step = 2.0
        
        for t in np.arange(self.view_start, self.view_start + self.view_duration, time_step):
            if t < 0:
                continue
            x = key_width + (t - self.view_start) * self.pixels_per_second * self.zoom_x
            if x > width:
                break
            self.create_line(x, 0, x, height - 30, fill=self.colors['grid'], width=1)
            self.create_text(x, height - 15, text=f"{t:.1f}s", 
                           fill=self.colors['text'], font=('Consolas', 8))
        
        # 绘制水平分隔线
        for pitch in range(self.min_pitch, self.max_pitch + 1, 12):
            y = height - ((pitch - self.min_pitch) / pitch_range) * (height - 30) - 15
            self.create_line(key_width, y, width, y, fill=self.colors['grid'], width=1)
        
        # 绘制音符
        for note in self.notes:
            if note.end < self.view_start or note.start > self.view_start + self.view_duration:
                continue
            
            x_start = key_width + (note.start - self.view_start) * self.pixels_per_second * self.zoom_x
            x_end = key_width + (note.end - self.view_start) * self.pixels_per_second * self.zoom_x
            y = height - ((note.pitch - self.min_pitch) / pitch_range) * (height - 30) - 15
            
            if x_start > width or x_end < key_width:
                continue
            
            # 根据力度选择颜色
            if note.velocity > 100:
                color = self.colors['note_high']
            elif note.velocity > 70:
                color = self.colors['note_mid']
            elif note.velocity > 40:
                color = self.colors['note_low']
            else:
                color = self.colors['note_faint']
            
            note_height = max(4, (height - 30) / pitch_range * 0.8)
            
            self.create_rectangle(
                max(key_width, x_start), y - note_height/2,
                min(width, x_end), y + note_height/2,
                fill=color, outline='#ffffff', width=1
            )
        
        # 绘制边框
        self.create_line(key_width, 0, key_width, height, fill='#555577', width=2)


class PianoRollFrame(tk.Frame):
    """钢琴卷帘容器（包含控制按钮）"""
    
    def __init__(self, parent, **kwargs):
        super().__init__(parent, **kwargs)
        
        # 工具栏
        toolbar = tk.Frame(self, bg='#2d2d44', height=40)
        toolbar.pack(fill=tk.X)
        toolbar.pack_propagate(False)
        
        # 缩放按钮
        tk.Button(toolbar, text="🔍+", command=self.zoom_in, bg='#2d2d44', fg='white',
                 relief=tk.FLAT, font=('Segoe UI', 10)).pack(side=tk.LEFT, padx=5)
        tk.Button(toolbar, text="🔍-", command=self.zoom_out, bg='#2d2d44', fg='white',
                 relief=tk.FLAT, font=('Segoe UI', 10)).pack(side=tk.LEFT, padx=5)
        tk.Button(toolbar, text="⟲ 重置", command=self.reset_view, bg='#2d2d44', fg='white',
                 relief=tk.FLAT, font=('Segoe UI', 10)).pack(side=tk.LEFT, padx=5)
        
        # 提示文字
        tk.Label(toolbar, text="(滚轮缩放，拖拽滚动)", bg='#2d2d44', fg='#999999',
                font=('Segoe UI', 9)).pack(side=tk.RIGHT, padx=10)
        
        # 钢琴卷帘画布
        self.canvas = ScrollablePianoRoll(self, width=800, height=400)
        self.canvas.pack(fill=tk.BOTH, expand=True)
    
    def set_data(self, features, duration, min_pitch, max_pitch):
        self.canvas.set_data(features, duration, min_pitch, max_pitch)
    
    def zoom_in(self):
        self.canvas.zoom_in()
    
    def zoom_out(self):
        self.canvas.zoom_out()
    
    def reset_view(self):
        self.canvas.reset_view()


# ============== GUI主界面 ==============

class MIDICompleteToolGUI:
    """MIDI完整工具GUI"""
    
    def __init__(self, root):
        self.root = root
        self.root.title("MIDI Complete Tool - 多功能MIDI工具")
        self.root.geometry("1400x900")
        self.root.minsize(1200, 800)
        
        # 主题色
        self.bg_color = '#f0f0f0'
        self.accent_color = '#2196F3'
        self.text_color = '#333333'
        
        # 数据
        self.current_midi = None
        self.current_file_path = None
        self.separator = None
        self.merger = MIDIMerger() if HAS_MIDO else None
        self.merger_files = []
        self.player = MIDIPlayer()
        self.last_merged_file = None
        
        # 初始化
        if HAS_PRETTY_MIDI:
            self.separator = MIDITrackSeparator()
        
        self._setup_styles()
        self._create_widgets()
        self._check_dependencies()
    
    def _check_dependencies(self):
        missing = []
        if not HAS_MIDO:
            missing.append("mido")
        if not HAS_PRETTY_MIDI:
            missing.append("pretty_midi")
        
        if missing:
            messagebox.showwarning(
                "依赖缺失",
                f"未安装以下库: {', '.join(missing)}\n\n"
                f"请运行: pip install {' '.join(missing)}"
            )
    
    def _setup_styles(self):
        style = ttk.Style()
        style.theme_use('clam')
        
        style.configure('Title.TLabel', font=('Segoe UI', 18, 'bold'), foreground=self.text_color)
        style.configure('Subtitle.TLabel', font=('Segoe UI', 11), foreground='#666666')
        style.configure('Card.TFrame', background='white', relief='solid', borderwidth=1)
        style.configure('Accent.TButton', font=('Segoe UI', 10, 'bold'), background=self.accent_color)
    
    def _create_widgets(self):
        # 主框架
        main_frame = ttk.Frame(self.root, padding="20")
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        # 标题
        title_frame = ttk.Frame(main_frame)
        title_frame.pack(fill=tk.X, pady=(0, 20))
        
        ttk.Label(title_frame, text="🎹 MIDI Complete Tool", 
                 style='Title.TLabel').pack(side=tk.LEFT)
        ttk.Label(title_frame, text="多功能MIDI分轨与合并工具", 
                 style='Subtitle.TLabel').pack(side=tk.LEFT, padx=(15, 0), pady=5)
        
        # 功能标签页
        notebook = ttk.Notebook(main_frame)
        notebook.pack(fill=tk.BOTH, expand=True)
        
        # 分轨标签页
        self._create_separator_tab(notebook)
        
        # 合并标签页
        self._create_merger_tab(notebook)
        
        # 播放器标签页
        self._create_player_tab(notebook)
        
        # 状态栏
        status_frame = ttk.Frame(main_frame)
        status_frame.pack(fill=tk.X, pady=(10, 0))
        
        self.progress = ttk.Progressbar(status_frame, mode='determinate', length=200)
        self.progress.pack(side=tk.LEFT, padx=(0, 10))
        
        self.status_label = ttk.Label(status_frame, text="就绪", foreground='#666666')
        self.status_label.pack(side=tk.LEFT)
    
    def _create_separator_tab(self, notebook):
        sep_frame = ttk.Frame(notebook, padding="10")
        notebook.add(sep_frame, text="✂️ 分轨工具")
        
        # 左右分割
        left_frame = ttk.Frame(sep_frame, width=350)
        left_frame.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))
        left_frame.pack_propagate(False)
        
        right_frame = ttk.Frame(sep_frame)
        right_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        # 左侧控制面板
        self._create_separator_controls(left_frame)
        
        # 右侧面板
        self._create_separator_view(right_frame)
    
    def _create_separator_controls(self, parent):
        # 文件选择
        file_card = ttk.LabelFrame(parent, text="文件选择", padding="15")
        file_card.pack(fill=tk.X, pady=(0, 15))
        
        self.sep_file_label = ttk.Label(file_card, text="未选择文件", 
                                       foreground='#999999', wraplength=280)
        self.sep_file_label.pack(fill=tk.X, pady=(0, 10))
        
        ttk.Button(file_card, text="📁 选择MIDI文件", 
                  command=self._sep_browse_file).pack(fill=tk.X)
        
        # 分轨策略
        strategy_card = ttk.LabelFrame(parent, text="分轨策略", padding="15")
        strategy_card.pack(fill=tk.X, pady=(0, 15))
        
        self.strategy_var = tk.StringVar(value="smart")
        
        strategies = [
            ("smart", "🧠 智能分轨（推荐）"),
            ("pitch_range", "🎵 按音高范围分轨"),
            ("velocity", "🔊 按力度分轨"),
            ("density", "📊 按音符密度分轨"),
            ("chord_melody", "🎼 和弦/旋律分离"),
            ("voice", "🎭 声部分离（SATB）"),
            ("clustering", "🔍 基于聚类分轨"),
            ("channel", "📻 按通道分轨"),
            ("program", "🎸 按乐器分轨"),
        ]
        
        for value, text in strategies:
            ttk.Radiobutton(strategy_card, text=text, variable=self.strategy_var,
                          value=value).pack(anchor=tk.W, pady=2)
        
        # 高级设置
        settings_card = ttk.LabelFrame(parent, text="高级设置", padding="15")
        settings_card.pack(fill=tk.X, pady=(0, 15))
        
        ttk.Label(settings_card, text="力度阈值:").pack(anchor=tk.W)
        self.velocity_scale = ttk.Scale(settings_card, from_=0, to=127, orient=tk.HORIZONTAL)
        self.velocity_scale.set(64)
        self.velocity_scale.pack(fill=tk.X, pady=(0, 10))
        
        ttk.Label(settings_card, text="密度阈值 (音符/秒):").pack(anchor=tk.W)
        self.density_scale = ttk.Scale(settings_card, from_=1, to=20, orient=tk.HORIZONTAL)
        self.density_scale.set(4)
        self.density_scale.pack(fill=tk.X, pady=(0, 10))
        
        ttk.Label(settings_card, text="聚类数量:").pack(anchor=tk.W)
        self.cluster_spin = ttk.Spinbox(settings_card, from_=2, to=8, width=10)
        self.cluster_spin.set(4)
        self.cluster_spin.pack(fill=tk.X, pady=(0, 10))
        
        # 输出设置
        output_card = ttk.LabelFrame(parent, text="输出设置", padding="15")
        output_card.pack(fill=tk.X, pady=(0, 15))
        
        self.quick_output_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(output_card, text="⚡ 快速输出（自动保存到同目录）",
                       variable=self.quick_output_var).pack(anchor=tk.W, pady=2)
        
        ttk.Label(output_card, text="自动在原文件同目录创建 output 文件夹",
                 foreground='gray', font=('Segoe UI', 9)).pack(anchor=tk.W, padx=(20, 0))
        
        # 操作按钮
        btn_frame = ttk.Frame(parent)
        btn_frame.pack(fill=tk.X, pady=(10, 0))
        
        self.sep_analyze_btn = ttk.Button(btn_frame, text="📊 分析MIDI",
                                         command=self._sep_analyze, state=tk.DISABLED)
        self.sep_analyze_btn.pack(fill=tk.X, pady=(0, 5))
        
        self.sep_start_btn = ttk.Button(btn_frame, text="✂️ 开始分轨",
                                       command=self._sep_start, state=tk.DISABLED)
        self.sep_start_btn.pack(fill=tk.X)
    
    def _create_separator_view(self, parent):
        # 可视化笔记本
        viz_notebook = ttk.Notebook(parent)
        viz_notebook.pack(fill=tk.BOTH, expand=True)
        
        # 钢琴卷帘标签页
        piano_frame = ttk.Frame(viz_notebook)
        viz_notebook.add(piano_frame, text="🎹 钢琴卷帘")
        
        self.piano_roll = PianoRollFrame(piano_frame)
        self.piano_roll.pack(fill=tk.BOTH, expand=True)
        
        # 统计标签页
        stats_frame = ttk.Frame(viz_notebook, padding="10")
        viz_notebook.add(stats_frame, text="📊 统计信息")
        
        self.stats_text = scrolledtext.ScrolledText(stats_frame, wrap=tk.WORD,
                                                    font=('Consolas', 10),
                                                    bg='#1e1e1e', fg='#00ff00')
        self.stats_text.pack(fill=tk.BOTH, expand=True)
        
        # 结果标签页
        result_frame = ttk.Frame(viz_notebook, padding="10")
        viz_notebook.add(result_frame, text="📁 分轨结果")
        
        self.sep_result_text = scrolledtext.ScrolledText(result_frame, wrap=tk.WORD,
                                                         font=('Segoe UI', 10))
        self.sep_result_text.pack(fill=tk.BOTH, expand=True)
    
    def _create_merger_tab(self, notebook):
        merge_frame = ttk.Frame(notebook, padding="10")
        notebook.add(merge_frame, text="🔗 合并工具")
        
        # 左右分割
        left_frame = ttk.Frame(merge_frame, width=350)
        left_frame.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))
        left_frame.pack_propagate(False)
        
        right_frame = ttk.Frame(merge_frame)
        right_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        # 左侧控制
        self._create_merger_controls(left_frame)
        
        # 右侧文件列表
        self._create_merger_file_list(right_frame)
    
    def _create_merger_controls(self, parent):
        # 合并方式
        mode_card = ttk.LabelFrame(parent, text="合并方式", padding="15")
        mode_card.pack(fill=tk.X, pady=(0, 15))
        
        self.merge_mode = tk.StringVar(value="extend")
        
        ttk.Radiobutton(mode_card, text="📏 扩展轨道（串烧）",
                       variable=self.merge_mode, value="extend").pack(anchor=tk.W, pady=2)
        ttk.Label(mode_card, text="   按时间顺序连接文件", 
                 foreground='gray', font=('Segoe UI', 9)).pack(anchor=tk.W)
        
        ttk.Radiobutton(mode_card, text="📚 添加轨道（叠加）",
                       variable=self.merge_mode, value="add").pack(anchor=tk.W, pady=(10, 2))
        ttk.Label(mode_card, text="   作为不同轨道叠加", 
                 foreground='gray', font=('Segoe UI', 9)).pack(anchor=tk.W)
        
        # 操作按钮
        btn_frame = ttk.Frame(parent)
        btn_frame.pack(fill=tk.X, pady=(10, 0))
        
        ttk.Button(btn_frame, text="➕ 添加MIDI文件",
                  command=self._merge_add_files).pack(fill=tk.X, pady=(0, 5))
        
        ttk.Button(btn_frame, text="▶️ 开始合并",
                  command=self._merge_start).pack(fill=tk.X, pady=(0, 5))
        
        ttk.Button(btn_frame, text="🗑️ 清空列表",
                  command=self._merge_clear).pack(fill=tk.X)
    
    def _create_merger_file_list(self, parent):
        # 文件列表框架
        list_frame = ttk.LabelFrame(parent, text="文件列表", padding="10")
        list_frame.pack(fill=tk.BOTH, expand=True)
        
        # 表格
        columns = ('序号', '文件名', 'BPM', '时长(秒)', '音符数')
        self.merge_tree = ttk.Treeview(list_frame, columns=columns, show='headings', height=15)
        
        for col in columns:
            self.merge_tree.heading(col, text=col)
            if col == '文件名':
                self.merge_tree.column(col, width=400)
            else:
                self.merge_tree.column(col, width=100, anchor='center')
        
        # 滚动条
        vsb = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.merge_tree.yview)
        hsb = ttk.Scrollbar(list_frame, orient=tk.HORIZONTAL, command=self.merge_tree.xview)
        self.merge_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        
        self.merge_tree.grid(row=0, column=0, sticky="nsew")
        vsb.grid(row=0, column=1, sticky="ns")
        hsb.grid(row=1, column=0, sticky="ew")
        
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)
        
        # 操作按钮
        btn_frame = ttk.Frame(list_frame)
        btn_frame.grid(row=0, column=2, sticky="ns", padx=5)
        
        ttk.Button(btn_frame, text="⬆️", command=self._merge_move_up).pack(fill=tk.X, pady=2)
        ttk.Button(btn_frame, text="⬇️", command=self._merge_move_down).pack(fill=tk.X, pady=2)
        ttk.Button(btn_frame, text="❌", command=self._merge_remove).pack(fill=tk.X, pady=2)
    
    # ============== 分轨功能方法 ==============
    
    def _sep_browse_file(self):
        file_path = filedialog.askopenfilename(
            title="选择MIDI文件",
            filetypes=[("MIDI files", "*.mid *.midi"), ("All files", "*.*")]
        )
        
        if file_path:
            self.current_file_path = file_path
            self.sep_file_label.config(text=os.path.basename(file_path), 
                                      foreground=self.text_color)
            
            try:
                if not HAS_PRETTY_MIDI or pm is None:
                    messagebox.showerror("错误", "请先安装pretty_midi")
                    return
                
                self.current_midi = pm.PrettyMIDI(file_path)
                
                self.sep_analyze_btn.config(state=tk.NORMAL)
                self.sep_start_btn.config(state=tk.NORMAL)
                
                # 自动分析
                self._sep_analyze()
                
            except Exception as e:
                messagebox.showerror("错误", f"无法加载MIDI文件:\n{str(e)}")
    
    def _sep_analyze(self):
        if not self.current_midi or not self.separator:
            return
        
        self.status_label.config(text="分析中...")
        
        try:
            stats = self.separator.analyze_midi(self.current_midi)
            features = self.separator.extract_features(self.current_midi)
            
            if "error" in stats:
                self.stats_text.delete(1.0, tk.END)
                self.stats_text.insert(tk.END, f"错误: {stats['error']}")
                return
            
            # 显示统计信息
            self.stats_text.delete(1.0, tk.END)
            info = f"""
╔══════════════════════════════════════════════════════════╗
║                    MIDI 文件分析结果                      ║
╚══════════════════════════════════════════════════════════╝

📊 基本信息:
  • 音符总数: {stats['note_count']}
  • 总时长: {stats['duration']:.2f} 秒
  • 乐器轨道数: {len(self.current_midi.instruments)}

🎵 音高统计:
  • 范围: {stats['pitch']['min']} - {stats['pitch']['max']} (MIDI note)
  • 跨度: {stats['pitch']['range']} 半音
  • 平均值: {stats['pitch']['mean']:.1f}

🔊 力度统计:
  • 范围: {stats['velocity']['min']} - {stats['velocity']['max']}
  • 平均值: {stats['velocity']['mean']:.1f}

⏱️ 时值统计:
  • 最短: {stats['duration_stats']['min']:.3f} 秒
  • 最长: {stats['duration_stats']['max']:.3f} 秒
  • 平均: {stats['duration_stats']['mean']:.3f} 秒

📈 密度统计:
  • 平均密度: {stats['density']['mean']:.2f} 音符/秒
  • 峰值密度: {stats['density']['max']} 音符/秒
"""
            self.stats_text.insert(tk.END, info)
            
            # 更新钢琴卷帘
            if features:
                pitches = [f.pitch for f in features]
                self.piano_roll.set_data(features, stats['duration'],
                                        min(pitches), max(pitches))
            
            self.status_label.config(text="分析完成")
            
        except Exception as e:
            messagebox.showerror("错误", f"分析失败:\n{str(e)}")
            self.status_label.config(text="分析失败")
    
    def _sep_start(self):
        if not self.current_midi or not self.current_file_path:
            messagebox.showwarning("警告", "请先选择MIDI文件")
            return
        
        # 判断是否使用快速输出
        if self.quick_output_var.get():
            # 快速输出：在原文件同目录下创建 output 文件夹
            input_dir = os.path.dirname(self.current_file_path)
            output_dir = os.path.join(input_dir, "output")
            os.makedirs(output_dir, exist_ok=True)
        else:
            # 弹出目录选择对话框
            output_dir = filedialog.askdirectory(title="选择输出目录")
            if not output_dir:
                return
        
        self.sep_start_btn.config(state=tk.DISABLED)
        self.sep_analyze_btn.config(state=tk.DISABLED)
        
        thread = threading.Thread(target=self._sep_process, args=(output_dir,))
        thread.daemon = True
        thread.start()
    
    def _sep_process(self, output_dir):
        try:
            self.root.after(0, lambda: self.status_label.config(text="分轨中..."))
            self.root.after(0, lambda: self.progress.start(10))
            
            strategy_map = {
                "smart": SeparationStrategy.SMART,
                "pitch_range": SeparationStrategy.BY_PITCH_RANGE,
                "velocity": SeparationStrategy.BY_VELOCITY,
                "density": SeparationStrategy.BY_DENSITY,
                "chord_melody": SeparationStrategy.BY_CHORD_MELODY,
                "voice": SeparationStrategy.BY_VOICE,
                "clustering": SeparationStrategy.BY_CLUSTERING,
                "channel": SeparationStrategy.BY_CHANNEL,
                "program": SeparationStrategy.BY_PROGRAM,
            }
            
            strategy = strategy_map.get(self.strategy_var.get(), SeparationStrategy.SMART)
            
            config = SeparationConfig(
                strategy=strategy,
                velocity_threshold=int(self.velocity_scale.get()),
                density_threshold=self.density_scale.get(),
                n_clusters=int(self.cluster_spin.get())
            )
            
            output_files = separate_midi_file(
                self.current_file_path,
                output_dir,
                strategy=strategy,
                config=config
            )
            
            self.root.after(0, lambda: self.progress.stop())
            self.root.after(0, lambda: self.progress.config(value=100))
            
            # 显示结果
            self.sep_result_text.delete(1.0, tk.END)
            result = f"""
╔══════════════════════════════════════════════════════════╗
║                    分轨完成 ✓                             ║
╚══════════════════════════════════════════════════════════╝

📁 输出目录: {output_dir}

🎵 生成文件列表:
"""
            for i, fp in enumerate(output_files, 1):
                size = os.path.getsize(fp) / 1024
                result += f"  {i}. {os.path.basename(fp)} ({size:.1f} KB)\n"
            
            result += f"\n共计: {len(output_files)} 个轨道\n"
            
            self.root.after(0, lambda: self.sep_result_text.insert(tk.END, result))
            self.root.after(0, lambda: self.status_label.config(text="分轨完成"))
            
            # 显示完成对话框，提供多个选项
            self._show_separation_complete_dialog(output_dir, output_files)
                
        except Exception as e:
            self.root.after(0, lambda: self.progress.stop())
            self.root.after(0, lambda: messagebox.showerror("错误", f"分轨失败:\n{str(e)}"))
            self.root.after(0, lambda: self.status_label.config(text="分轨失败"))
        
        finally:
            self.root.after(0, lambda: self.sep_start_btn.config(state=tk.NORMAL))
            self.root.after(0, lambda: self.sep_analyze_btn.config(state=tk.NORMAL))
    
    def _show_separation_complete_dialog(self, output_dir, output_files):
        """显示分轨完成对话框，提供播放或打开文件夹选项"""
        dialog = tk.Toplevel(self.root)
        dialog.title("分轨完成")
        dialog.geometry("500x400")
        dialog.transient(self.root)
        dialog.grab_set()
        
        # 标题
        ttk.Label(dialog, text="✅ 分轨完成！", font=('Segoe UI', 16, 'bold')).pack(pady=15)
        
        # 输出目录信息
        ttk.Label(dialog, text=f"输出目录：{output_dir}", 
                 wraplength=450, justify=tk.LEFT).pack(pady=5)
        
        # 文件列表
        list_frame = ttk.Frame(dialog)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=20, pady=10)
        
        scrollbar = ttk.Scrollbar(list_frame)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        file_listbox = tk.Listbox(list_frame, yscrollcommand=scrollbar.set, height=10)
        for i, fp in enumerate(output_files, 1):
            size = os.path.getsize(fp) / 1024
            file_listbox.insert(tk.END, f"{i}. {os.path.basename(fp)} ({size:.1f} KB)")
        file_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.config(command=file_listbox.yview)
        
        # 按钮区域
        btn_frame = ttk.Frame(dialog)
        btn_frame.pack(pady=15)
        
        def play_first():
            """播放第一个分轨文件"""
            if output_files:
                first_file = output_files[0]
                if self.player.load(first_file):
                    self.player_file_label.config(text=os.path.basename(first_file), 
                                                 foreground=self.text_color)
                    self._update_player_time(0, self.player.get_duration())
                    self.player.play(callback=self._player_position_callback)
                    self.play_btn.config(text="⏸️ 暂停")
                    dialog.destroy()
                    messagebox.showinfo("播放", f"正在播放：{os.path.basename(first_file)}")
        
        def open_folder():
            """打开输出文件夹"""
            try:
                os.startfile(output_dir)
            except:
                messagebox.showerror("错误", "无法打开文件夹")
        
        def close_dialog():
            dialog.destroy()
        
        def merge_separated_files():
            """合并所有分轨文件"""
            if len(output_files) < 2:
                messagebox.showwarning("提示", "至少需要2个分轨文件才能合并")
                return
            
            # 生成合并后的文件名
            base_name = os.path.splitext(os.path.basename(self.current_file_path))[0]
            merged_filename = f"{base_name}_merged.mid"
            merged_filepath = os.path.join(output_dir, merged_filename)
            
            dialog.destroy()
            
            # 在新线程中执行合并
            def merge_thread():
                try:
                    self.root.after(0, lambda: self.status_label.config(text="正在合并分轨文件..."))
                    self.root.after(0, lambda: self.progress.start(10))
                    
                    # 使用添加轨道模式合并
                    success = self.merger.add_tracks(output_files, merged_filepath)
                    
                    self.root.after(0, lambda: self.progress.stop())
                    
                    if success:
                        self.root.after(0, lambda: self._show_merge_separated_complete(merged_filepath))
                    else:
                        self.root.after(0, lambda: messagebox.showerror("错误", "合并分轨文件失败"))
                        self.root.after(0, lambda: self.status_label.config(text="合并失败"))
                        
                except Exception as e:
                    self.root.after(0, lambda: self.progress.stop())
                    self.root.after(0, lambda: messagebox.showerror("错误", f"合并失败:\n{str(e)}"))
                    self.root.after(0, lambda: self.status_label.config(text="合并失败"))
            
            threading.Thread(target=merge_thread, daemon=True).start()
        
        # 创建按钮
        btn_row1 = ttk.Frame(dialog)
        btn_row1.pack(pady=5)
        
        ttk.Button(btn_row1, text="▶️ 播放第一个", command=play_first).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_row1, text="📁 打开文件夹", command=open_folder).pack(side=tk.LEFT, padx=5)
        
        # 添加合并按钮（突出显示）
        btn_row2 = ttk.Frame(dialog)
        btn_row2.pack(pady=5)
        
        merge_btn = tk.Button(btn_row2, text="🔗 合并分轨文件", 
                             command=merge_separated_files,
                             bg='#FF9800', fg='white', font=('Segoe UI', 10, 'bold'),
                             relief=tk.RAISED, padx=10)
        merge_btn.pack(side=tk.LEFT, padx=5)
        
        ttk.Button(btn_row2, text="关闭", command=close_dialog).pack(side=tk.LEFT, padx=5)
        
        # 提示文字
        ttk.Label(dialog, text="💡 提示：合并分轨文件会将所有分轨作为不同轨道叠加到一个MIDI文件中",
                 foreground='gray', font=('Segoe UI', 9), wraplength=450).pack(pady=5)
        
        # 居中显示
        dialog.update_idletasks()
        x = (dialog.winfo_screenwidth() // 2) - (500 // 2)
        y = (dialog.winfo_screenheight() // 2) - (450 // 2)
        dialog.geometry(f"500x450+{x}+{y}")
    
    def _show_merge_separated_complete(self, merged_filepath):
        """显示分轨合并完成对话框"""
        result = messagebox.askyesnocancel(
            "合并完成",
            f"分轨文件已合并完成！\n\n保存位置：\n{merged_filepath}\n\n"
            f"【是】立即播放合并后的文件\n"
            f"【否】仅保存文件\n"
            f"【取消】打开输出文件夹"
        )
        
        if result is True:  # 是 - 播放
            if self.player.load(merged_filepath):
                self.player_file_label.config(text=os.path.basename(merged_filepath),
                                             foreground=self.text_color)
                self._update_player_time(0, self.player.get_duration())
                self.player.play(callback=self._player_position_callback)
                self.play_btn.config(text="⏸️ 暂停")
                self.status_label.config(text=f"正在播放: {os.path.basename(merged_filepath)}")
                messagebox.showinfo("播放", f"正在播放合并后的文件：{os.path.basename(merged_filepath)}")
        elif result is None:  # 取消 - 打开文件夹
            try:
                os.startfile(os.path.dirname(merged_filepath))
            except:
                pass
        else:  # 否 - 仅保存
            self.status_label.config(text="合并完成")
            messagebox.showinfo("完成", f"合并后的文件已保存至：\n{merged_filepath}")
    
    # ============== 合并功能方法 ==============
    
    def _merge_add_files(self):
        files = filedialog.askopenfilenames(
            title="选择MIDI文件",
            filetypes=[("MIDI files", "*.mid *.midi"), ("All files", "*.*")]
        )
        
        for filepath in files:
            if not os.path.exists(filepath):
                continue
            
            if any(item['path'] == filepath for item in self.merger_files):
                continue
            
            info = self.merger.get_midi_info(filepath) if self.merger else {'error': 'no merger'}
            
            if 'error' in info:
                continue
            
            self.merger_files.append({
                'path': filepath,
                'filename': os.path.basename(filepath),
                'info': info
            })
        
        self._merge_update_tree()
        self.status_label.config(text=f"已添加 {len(files)} 个文件")
    
    def _merge_update_tree(self):
        for item in self.merge_tree.get_children():
            self.merge_tree.delete(item)
        
        for i, item in enumerate(self.merger_files, 1):
            info = item['info']
            self.merge_tree.insert('', tk.END, values=(
                i, item['filename'], info.get('bpm', '-'),
                info.get('duration_seconds', '-'), info.get('note_count', '-')
            ))
    
    def _merge_move_up(self):
        selection = self.merge_tree.selection()
        if not selection:
            return
        
        index = self.merge_tree.index(selection[0])
        if index > 0:
            self.merger_files[index], self.merger_files[index-1] = \
                self.merger_files[index-1], self.merger_files[index]
            self._merge_update_tree()
            children = self.merge_tree.get_children()
            if index - 1 < len(children):
                self.merge_tree.selection_set(children[index - 1])
    
    def _merge_move_down(self):
        selection = self.merge_tree.selection()
        if not selection:
            return
        
        index = self.merge_tree.index(selection[0])
        if index < len(self.merger_files) - 1:
            self.merger_files[index], self.merger_files[index+1] = \
                self.merger_files[index+1], self.merger_files[index]
            self._merge_update_tree()
            children = self.merge_tree.get_children()
            if index + 1 < len(children):
                self.merge_tree.selection_set(children[index + 1])
    
    def _merge_remove(self):
        selection = self.merge_tree.selection()
        if not selection:
            return
        
        for item in selection:
            index = self.merge_tree.index(item)
            if 0 <= index < len(self.merger_files):
                del self.merger_files[index]
        
        self._merge_update_tree()
    
    def _merge_clear(self):
        if not self.merger_files:
            return
        
        if messagebox.askyesno("确认", "确定要清空所有文件吗?"):
            self.merger_files.clear()
            self._merge_update_tree()
    
    def _merge_start(self):
        if len(self.merger_files) < 2:
            messagebox.showwarning("提示", "请至少添加2个MIDI文件")
            return
        
        mode = self.merge_mode.get()
        default_name = "merged_extended.mid" if mode == "extend" else "merged_multitrack.mid"
        
        output_file = filedialog.asksaveasfilename(
            title="保存合并后的MIDI文件",
            defaultextension=".mid",
            initialfile=default_name,
            filetypes=[("MIDI files", "*.mid"), ("All files", "*.*")]
        )
        
        if not output_file:
            return
        
        files = [item['path'] for item in self.merger_files]
        
        def progress_callback(current, total, message):
            self.root.after(0, lambda: self._merge_update_progress(current, total, message))
        
        def merge_thread():
            try:
                self.root.after(0, lambda: self.status_label.config(text="合并中..."))
                self.root.after(0, lambda: self.progress.start(10))
                
                if mode == "extend":
                    success = self.merger.extend_tracks(files, output_file, progress_callback)
                else:
                    success = self.merger.add_tracks(files, output_file, progress_callback)
                
                self.root.after(0, lambda: self.progress.stop())
                
                if success:
                    self.root.after(0, lambda: self._merge_success(output_file))
                else:
                    self.root.after(0, lambda: messagebox.showerror("错误", "合并失败"))
                    self.root.after(0, lambda: self.status_label.config(text="合并失败"))
                    
            except Exception as e:
                self.root.after(0, lambda: self.progress.stop())
                self.root.after(0, lambda: messagebox.showerror("错误", f"合并失败:\n{str(e)}"))
                self.root.after(0, lambda: self.status_label.config(text="合并失败"))
        
        threading.Thread(target=merge_thread, daemon=True).start()
    
    def _merge_update_progress(self, current, total, message):
        if total > 0:
            self.progress.config(value=(current / total) * 100)
        self.status_label.config(text=message)
    
    def _merge_success(self, output_file):
        """合并成功后的处理"""
        self.last_merged_file = output_file
        self.status_label.config(text="合并完成")
        
        # 自动加载到播放器
        if self.player.load(output_file):
            self.player_file_label.config(text=os.path.basename(output_file), 
                                         foreground=self.text_color)
            self._update_player_time(0, self.player.get_duration())
        
        # 询问是否播放
        result = messagebox.askyesnocancel(
            "合并完成", 
            f"合并完成!\n\n已保存至:\n{output_file}\n\n是否在播放器中播放？\n"
            "【是】立即播放\n【否】仅保存\n【取消】打开输出文件夹"
        )
        
        if result is True:  # 是 - 播放
            # 切换到播放器标签页（索引为2）
            # 需要访问notebook来选择标签页
            # 简化处理：直接开始播放
            self.player.play(callback=self._player_position_callback)
            self.play_btn.config(text="⏸️ 暂停")
            messagebox.showinfo("播放", "已开始播放合并后的MIDI文件")
        elif result is None:  # 取消 - 打开文件夹
            try:
                os.startfile(os.path.dirname(output_file))
            except:
                pass
    
    # ============== 播放器标签页 ==============
    
    def _create_player_tab(self, notebook):
        """创建播放器标签页"""
        player_frame = ttk.Frame(notebook, padding="20")
        notebook.add(player_frame, text="▶️ MIDI播放器")
        
        # 标题
        title_label = ttk.Label(player_frame, text="🎵 MIDI播放器", 
                               font=('Segoe UI', 16, 'bold'))
        title_label.pack(pady=(0, 20))
        
        # 文件选择区域
        file_frame = ttk.LabelFrame(player_frame, text="选择MIDI文件", padding="15")
        file_frame.pack(fill=tk.X, pady=(0, 20))
        
        self.player_file_label = ttk.Label(file_frame, text="未选择文件", 
                                          foreground='#999999')
        self.player_file_label.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 10))
        
        ttk.Button(file_frame, text="📁 选择文件", 
                  command=self._player_browse_file).pack(side=tk.RIGHT)
        
        # 播放信息区域
        info_frame = ttk.LabelFrame(player_frame, text="播放信息", padding="15")
        info_frame.pack(fill=tk.X, pady=(0, 20))
        
        self.player_time_label = ttk.Label(info_frame, text="00:00 / 00:00", 
                                          font=('Consolas', 14))
        self.player_time_label.pack(pady=5)
        
        # 进度条
        self.player_progress = ttk.Scale(info_frame, from_=0, to=100, 
                                        orient=tk.HORIZONTAL, command=self._player_seek)
        self.player_progress.set(0)
        self.player_progress.pack(fill=tk.X, pady=5)
        
        # 控制按钮区域
        control_frame = ttk.Frame(player_frame)
        control_frame.pack(pady=20)
        
        # 播放/暂停/停止按钮
        # 使用 tk.Button 而不是 ttk.Button，因为 ttk.Button 不支持 font 参数
        btn_font = ('Segoe UI', 12, 'bold')
        
        tk.Button(control_frame, text="⏮️", command=self._player_skip_backward,
                 width=10, font=btn_font, bg='#2196F3', fg='white',
                 relief=tk.RAISED).pack(side=tk.LEFT, padx=5)
        
        self.play_btn = tk.Button(control_frame, text="▶️ 播放", 
                                  command=self._player_toggle_play,
                                  width=10, font=btn_font, bg='#4CAF50', fg='white',
                                  relief=tk.RAISED)
        self.play_btn.pack(side=tk.LEFT, padx=5)
        
        tk.Button(control_frame, text="⏹️ 停止", command=self._player_stop,
                 width=10, font=btn_font, bg='#f44336', fg='white',
                 relief=tk.RAISED).pack(side=tk.LEFT, padx=5)
        
        tk.Button(control_frame, text="⏭️", command=self._player_skip_forward,
                 width=10, font=btn_font, bg='#2196F3', fg='white',
                 relief=tk.RAISED).pack(side=tk.LEFT, padx=5)
        
        # 提示信息
        hint_frame = ttk.LabelFrame(player_frame, text="使用说明", padding="15")
        hint_frame.pack(fill=tk.BOTH, expand=True, pady=(10, 0))
        
        hint_text = """
使用说明：
1. 点击"选择文件"按钮选择要播放的MIDI文件
2. 点击"播放"按钮开始播放
3. 使用进度条可以跳转到指定位置
4. 支持快进/快退10秒
5. 在合并文件后，可以直接切换到播放器标签页播放

提示：
• 需要安装 pygame 库才能播放MIDI
• 安装命令：pip install pygame
        """
        
        hint_label = ttk.Label(hint_frame, text=hint_text, justify=tk.LEFT,
                              font=('Segoe UI', 10), wraplength=600)
        hint_label.pack(anchor=tk.W)
        
        # 启动进度更新定时器
        self._start_player_update()
    
    def _player_browse_file(self):
        """播放器 - 选择文件"""
        file_path = filedialog.askopenfilename(
            title="选择MIDI文件",
            filetypes=[("MIDI files", "*.mid *.midi"), ("All files", "*.*")]
        )
        
        if file_path:
            if self.player.load(file_path):
                self.player_file_label.config(text=os.path.basename(file_path), 
                                             foreground=self.text_color)
                self._update_player_time(0, self.player.get_duration())
                self.status_label.config(text=f"已加载: {os.path.basename(file_path)}")
            else:
                messagebox.showerror("错误", "无法加载MIDI文件")
    
    def _player_toggle_play(self):
        """播放器 - 播放/暂停切换"""
        if not self.player.current_file:
            messagebox.showwarning("提示", "请先选择MIDI文件")
            return
        
        if self.player.is_playing:
            if self.player.is_paused:
                self.player.resume()
                self.play_btn.config(text="⏸️ 暂停")
            else:
                self.player.pause()
                self.play_btn.config(text="▶️ 播放")
        else:
            # 开始播放
            self.player.play(callback=self._player_position_callback)
            self.play_btn.config(text="⏸️ 暂停")
    
    def _player_stop(self):
        """播放器 - 停止"""
        self.player.stop()
        self.play_btn.config(text="▶️ 播放")
        self._update_player_time(0, self.player.get_duration())
        self.player_progress.set(0)
    
    def _player_seek(self, value):
        """播放器 - 跳转到指定位置"""
        if self.player.total_duration > 0:
            position = float(value) / 100 * self.player.total_duration
            self.player.seek(position)
            self._update_player_time(position, self.player.total_duration)
    
    def _player_skip_forward(self):
        """播放器 - 快进10秒"""
        new_pos = self.player.get_position() + 10
        self.player.seek(new_pos)
        self._update_player_time(new_pos, self.player.get_duration())
    
    def _player_skip_backward(self):
        """播放器 - 快退10秒"""
        new_pos = max(0, self.player.get_position() - 10)
        self.player.seek(new_pos)
        self._update_player_time(new_pos, self.player.get_duration())
    
    def _player_position_callback(self, position, duration):
        """播放器位置回调 - 更新进度"""
        # 使用after在主线程更新UI
        self.root.after(0, lambda: self._update_player_ui(position, duration))
    
    def _update_player_ui(self, position, duration):
        """更新播放器UI"""
        self._update_player_time(position, duration)
        if duration > 0:
            progress = (position / duration) * 100
            self.player_progress.set(progress)
    
    def _update_player_time(self, position, duration):
        """更新时间显示"""
        pos_str = self._format_time(position)
        dur_str = self._format_time(duration)
        self.player_time_label.config(text=f"{pos_str} / {dur_str}")
    
    def _format_time(self, seconds):
        """格式化时间显示"""
        minutes = int(seconds // 60)
        secs = int(seconds % 60)
        return f"{minutes:02d}:{secs:02d}"
    
    def _start_player_update(self):
        """启动播放器UI更新定时器"""
        def update():
            if self.player.is_playing and not self.player.is_paused:
                self._update_player_ui(self.player.get_position(), 
                                      self.player.get_duration())
            self.root.after(100, update)  # 每100ms更新一次
        
        self.root.after(100, update)
    
    def _play_last_merged_file(self):
        """播放最后合并的文件"""
        if self.last_merged_file and os.path.exists(self.last_merged_file):
            if self.player.load(self.last_merged_file):
                self.player_file_label.config(text=os.path.basename(self.last_merged_file), 
                                             foreground=self.text_color)
                self._update_player_time(0, self.player.get_duration())
                # 切换到播放器标签页
                # 注意：这里需要在创建notebook时保存引用


def main():
    root = tk.Tk()
    
    try:
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except:
        pass
    
    app = MIDICompleteToolGUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
