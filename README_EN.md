# MIDI Complete Tool

A comprehensive MIDI processing tool that integrates **track separation**, **merging**, and **playback** functions with **scrollable and zoomable piano roll visualization**.

## Features

### ✂️ Track Separation Tool

Split a single MIDI file into multiple tracks using different strategies.

#### Supported Separation Strategies:
- **🧠 Smart Separation (Recommended)** - Automatically selects the best strategy based on note characteristics
- **🎵 By Pitch Range** - Separates notes into Bass/Mid/High ranges
- **🔊 By Velocity** - Separates by volume (Soft/Loud)
- **📊 By Note Density** - Separates based on note density
- **🎼 Chord/Melody Separation** - Separates chord accompaniment from melodic lines
- **🎭 Voice Separation (SATB)** - Separates into Soprano/Alto/Tenor/Bass four voices
- **🔍 Clustering-based** - Uses K-means algorithm for automatic grouping
- **📻 By Channel** - Separates by MIDI channel
- **🎸 By Program** - Separates by instrument type

### 🔗 Merge Tool

Merge multiple MIDI files into a single file.

#### Merge Modes:
- **📏 Extend Tracks (Concatenate)** - Connect multiple MIDI files sequentially in time, suitable for making song medleys
- **📚 Add Tracks (Overlay)** - Overlay multiple MIDI files as different tracks, suitable for multi-instrument ensembles

#### Features:
- ✅ **Preserves original playback tempo (BPM)**
- ✅ Automatically handles different ticks_per_beat
- ✅ Supports adjusting file order
- ✅ Real-time display of file information (BPM, duration, note count)

### 🎹 Piano Roll Visualization

Scrollable and zoomable piano roll view for intuitive visualization of MIDI note distribution.

#### Visualization Features:
- 🖱️ **Mouse Wheel Zoom** - Zoom in/out on the timeline
- ✋ **Drag to Scroll** - Move left/right on the timeline
- 🎹 **Piano Keyboard** - Displays piano keys corresponding to pitches on the left side
- 🎨 **Velocity Colors** - Different colors based on note velocity
- 📊 **Time Grid** - Displays time scale for easy positioning

### ▶️ MIDI Player

Built-in MIDI player that can play MIDI files directly, including merged files.

#### Player Features:
- ▶️ **Play/Pause** - Control playback state
- ⏹️ **Stop** - Stop playback and reset
- 📊 **Progress Bar** - Visual display of playback progress, supports drag-to-seek
- ⏭️ **Fast Forward/Rewind** - Skip forward/backward by 10 seconds
- ⏱️ **Time Display** - Shows current playback time and total duration
- 🔄 **Auto-load** - Automatically loads to the player after merging is complete

### 🔗 Post-Separation Merge

After track separation, you can merge all separated files into a single MIDI file:

1. Click the "🔗 Merge Separated Files" button in the completion dialog
2. The system will automatically overlay all separated tracks as different tracks into one MIDI
3. After merging, options will pop up:
   - **【Yes】** - Play the merged file immediately
   - **【No】** - Just save the merged file
   - **【Cancel】** - Open the output folder

**Use Cases**:
- Merge Chord/Melody separated files to get a complete piece
- Merge SATB four-part separated files to get a choir score
- Merge different pitch tracks for overall audition

## Installation

```bash
pip install -r requirements.txt
```

Dependencies:
- `mido>=1.2.10` - MIDI file processing
- `pretty_midi>=0.9.0` - MIDI analysis and separation
- `numpy>=1.21.0` - Numerical computing
- `pygame>=2.5.0` - MIDI playback

## Usage

### Launch the Application

```bash
python midi_complete_tool.py
```

### Using the Separation Tool

1. Click the "✂️ Separation Tool" tab at the top
2. Click the "📁 Select MIDI File" button to choose a MIDI file to separate
3. Select the separation strategy (Smart is default)
4. (Optional) Adjust advanced settings (velocity threshold, density threshold, cluster count)
5. **Output Settings**:
   - Check "⚡ Quick Output": Automatically saves to an `output` folder in the same directory as the source file (recommended)
   - Uncheck: A dialog will pop up for you to select the output directory
6. Click "📊 Analyze MIDI" to view analysis and visualization
7. In the piano roll view, you can **mouse wheel zoom**, **drag to scroll** to view note distribution
8. Click the "✂️ Start Separation" button and wait for separation to complete
9. After separation, a dialog will pop up with options:
   - **▶️ Play First**: Play the first separated track directly
   - **📁 Open Folder**: Open the output folder
   - **🔗 Merge Separated Files**: Merge all separated files into one MIDI file (overlay as different tracks)
   - **Close**: Just close the dialog

### Using the Merge Tool

1. Click the "🔗 Merge Tool" tab at the top
2. Select the merge mode (Extend Tracks or Add Tracks)
3. Click the "➕ Add MIDI Files" button to add files to merge
4. (Optional) Use Move Up/Move Down buttons to adjust file order
5. Click the "▶️ Start Merge" button
6. Select save location and filename, wait for merging to complete
7. After completion, a prompt will ask whether to play the merged file
8. Click 【Yes】to play immediately, 【No】to just save, 【Cancel】to open the output folder

### Using the Player

1. Click the "▶️ MIDI Player" tab at the top
2. Click the "📁 Select File" button to choose a MIDI file to play
3. Click the "▶️ Play" button to start playback
4. Use the progress bar to seek to a specific position
5. Click "⏸️ Pause" to pause playback, click "▶️ Play" to continue
6. Click "⏹️ Stop" to stop playback
7. Use "⏮️" and "⏭️" buttons to fast forward/rewind by 10 seconds

**Tip**: After merging files, the file is automatically loaded into the player. You can directly switch to the Player tab to play.

## Technical Features

- **Dual Library Support**: Uses `mido` for merging, uses `pretty_midi` for separation
- **Tempo Preservation**: Automatically preserves original file BPM when merging, playback speed won't change
- **Smart Algorithms**: 9 separation strategies, adapting to different music types
- **Visualization Interaction**: Scrollable and zoomable piano roll for intuitive note distribution viewing
- **Built-in Playback**: Uses `pygame` to play MIDI files, supports progress control and seeking
- **Modern Interface**: Uses ttk theme, supports high DPI display
- **Multi-threaded Processing**: Separation, merging, and playback operations don't block the interface

## File Structure

```
midi_complete_tool/
├── midi_complete_tool.py    # Main program file (contains all functions)
├── requirements.txt         # Dependency list
├── README.md               # Documentation (Chinese)
├── README_EN.md            # Documentation (English)
├── launcher.ico            # Application icon
└── dist/
    └── MIDI_Complete_Tool.exe    # Packaged executable (Windows)
```

## Notes

1. **Dependency Installation**: Please ensure all dependencies are installed before use
2. **File Encoding**: The merge tool automatically filters non-ASCII characters from filenames
3. **Tempo Preservation**: Merged files will retain the tempo settings of the first file
4. **Large File Processing**: Processing large MIDI files may take some time, please be patient
5. **Visualization Memory**: Very large MIDI files may require more memory for visualization
6. **Audio Playback**: Playback functionality requires system support for MIDI audio output
7. **Windows Users**: May need to install MIDI drivers or sound sources to hear sound

## Changelog

### v1.3.0 (2026-02-07)
- 🔗 Added post-separation merge feature
- 🎵 Separated files can be directly merged into one MIDI
- ▶️ Can play or save after merging
- 🎼 Supports overlaying multiple tracks as different tracks

### v1.2.0 (2026-02-07)
- ⚡ Added quick output feature
- 📁 Can directly play the first file after separation
- 🔄 Separated files are automatically saved to the output folder in the same directory
- ✅ Optimized post-separation interaction experience

### v1.1.0 (2026-02-07)
- ▶️ Added MIDI player functionality
- 🔄 Automatically loads to player after merging is complete
- 📊 Player supports progress bar drag-to-seek
- ⏭️ Supports fast forward/rewind by 10 seconds
- 🎵 Play/Pause/Stop controls

### v1.0.0 (2026-02-07)
- ✨ Initial release
- ✂️ Integrated track separation functionality (9 strategies)
- 🔗 Integrated merge functionality (2 modes)
- 🎹 Added scrollable piano roll visualization
- 📊 Statistical information display
- 🎨 Modern GUI interface

## Clustering Algorithm Details

The tool uses **K-means Clustering** for the clustering-based separation strategy:

### Feature Extraction
Each note is converted to a 4-dimensional feature vector:
- **pitch** - MIDI note number (0-127)
- **velocity** - Note intensity (0-127)
- **duration** - Note duration (seconds)
- **start** - Note start time (seconds)

### Feature Weights
```python
{
    'pitch': 1.0,      # Highest weight for pitch
    'velocity': 0.5,   # Velocity
    'duration': 0.5,   # Duration
    'timing': 0.8      # Time position
}
```

### Algorithm Flow
1. Extract 4-dimensional features from all notes
2. Standardize features (z-score normalization)
3. Apply weight adjustments
4. K-means++ initialization of centroids
5. Iterative assignment and update (max 20 iterations)
6. Name tracks based on cluster result characteristics
7. Generate corresponding MIDI files

## License

MIT License

## Acknowledgments

Integrated development based on the following projects:
- MIDI_Separator_GUI
- midi_merger_gui

---

For questions or suggestions, please provide feedback!
