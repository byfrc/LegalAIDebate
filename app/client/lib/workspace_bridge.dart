import 'dart:convert';
import 'dart:math';

/// Host-owned identity for one page instance. Never accept a conversation,
/// capability kind, model or permission supplied by a frame.
class WorkspaceBridge {
  static const protocol = 1;
  static final _random = Random.secure();
  static String _nonce() =>
      base64UrlEncode(List.generate(32, (_) => _random.nextInt(256)));

  final String proof = _nonce();
  final String instance = _nonce();
  final int epoch;
  final _seen = <String>{};

  WorkspaceBridge(this.epoch);

  Map<String, dynamic> get identity =>
      {'protocol': protocol, 'instance': instance, 'epoch': epoch};

  void verify(Map<String, dynamic> data) {
    if (data['protocol'] != protocol ||
        data['instance'] != instance ||
        data['epoch'] != epoch) throw StateError('expired');
  }

  String accept(Map<String, dynamic> page, Map<String, dynamic> data) {
    final request = data['request'];
    if (request is! String || request.isEmpty || !_seen.add(request)) {
      throw StateError('stale');
    }
    final declarations =
        page['capabilities'] is List ? page['capabilities'] : page['actions'];
    final action =
        (declarations as List).singleWhere((a) => a['id'] == data['id']);
    final payload = data['payload'] ?? <String, dynamic>{};
    if (payload is! Map ||
        payload.containsKey('image_ids') ||
        jsonEncode(payload).length > 34000) throw StateError('invalid');
    return action['kind'];
  }
}
