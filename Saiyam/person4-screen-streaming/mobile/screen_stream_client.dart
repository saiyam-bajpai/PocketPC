/// Phone-side data layer for screen viewing. Pure Dart: no UI and no socket.
/// Person 3 provides the connection; Person 1 renders the frames.
library;

import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

class StreamFrame {
  StreamFrame(this.streamId, this.seq, this.timestampMs, this.width,
      this.height, this.jpeg);

  static const headerSize = 24;

  final int streamId, seq, timestampMs, width, height;
  final Uint8List jpeg;

  /// Returns null if the bytes are not a PocketPC version 1 frame.
  static StreamFrame? tryParse(Uint8List bytes) {
    if (bytes.length < headerSize ||
        bytes[0] != 0x50 ||
        bytes[1] != 0x50 ||
        bytes[2] != 1) {
      return null;
    }
    final data = ByteData.sublistView(bytes);
    return StreamFrame(
      data.getUint32(4),
      data.getUint32(8),
      data.getUint64(12),
      data.getUint16(20),
      data.getUint16(22),
      Uint8List.sublistView(bytes, headerSize),
    );
  }
}

class ScreenStreamClient {
  ScreenStreamClient(this.send);

  /// Sends one JSON text message over the authenticated connection.
  final void Function(String text) send;

  final _frames = StreamController<StreamFrame>.broadcast();
  final _events = StreamController<Map<String, dynamic>>.broadcast();
  int? _streamId;
  bool _wanted = false;

  Stream<StreamFrame> get frames => _frames.stream;

  /// stream.started, stream.stopped, stream.stats, stream.error, stream.monitors
  Stream<Map<String, dynamic>> get events => _events.stream;

  void start({int maxWidth = 1280, int maxHeight = 720, int fps = 20,
      int quality = 60, int monitor = 1}) {
    _wanted = true;
    _streamId = null;
    _send('stream.start', {
      'max_width': maxWidth,
      'max_height': maxHeight,
      'fps': fps,
      'quality': quality,
      'monitor': monitor,
    });
  }

  /// Call when the viewer screen closes or the app goes to the background.
  void stop() {
    _wanted = false;
    _streamId = null;
    _send('stream.stop');
  }

  /// Keys: max_width, max_height, fps, quality, monitor.
  void updateConfig(Map<String, int> changes) => _send('stream.config', changes);

  void requestMonitors() => _send('stream.monitors');

  /// Call once each frame is on screen. Without it the PC stops sending.
  void ack(StreamFrame frame) =>
      _send('stream.ack', {'stream_id': frame.streamId, 'seq': frame.seq});

  /// Pass every incoming socket message here. Returns true if it was consumed.
  bool handleMessage(Object? data) {
    if (data is List<int>) {
      final frame = StreamFrame.tryParse(
          data is Uint8List ? data : Uint8List.fromList(data));
      if (frame == null) return false;
      if (_wanted && !_frames.isClosed && frame.streamId == _streamId) {
        _frames.hasListener ? _frames.add(frame) : ack(frame);
      }
      return true;
    }
    if (data is! String) return false;
    final Object? msg;
    try {
      msg = jsonDecode(data);
    } on FormatException {
      return false;
    }
    if (msg is! Map<String, dynamic>) return false;
    final type = msg['type'];
    if (type is! String || !type.startsWith('stream.')) return false;
    if (type == 'stream.started' && _wanted) {
      _streamId = msg['stream_id'] as int?;
    } else if (type == 'stream.stopped' && msg['stream_id'] == _streamId) {
      _streamId = null;
    }
    if (!_events.isClosed) _events.add(msg);
    return true;
  }

  void dispose() {
    _frames.close();
    _events.close();
  }

  void _send(String type, [Map<String, Object?> fields = const {}]) =>
      send(jsonEncode({'v': 1, 'type': type, ...fields}));
}
