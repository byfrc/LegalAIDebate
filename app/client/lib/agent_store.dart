import 'dart:convert';
import 'dart:typed_data';
import 'desktop_service.dart';

Json cloneMap(Json value) => jsonDecode(jsonEncode(value)) as Json;

// Old v2 exports can list a connected action again as a requirement.
// Filter for display and validation without modifying the historical snapshot.
List<String> missingCapabilities(Json? page) {
  final actions = page?['capabilities'] ?? page?['actions'] ?? const [];
  final connected = {
    for (final a in actions) ...[a['id'], a['kind']]
  };
  return [
    for (final name in page?['required_capabilities'] ?? const [])
      if (!connected.contains(name)) name as String
  ];
}

class AgentStore {
  final Api api;
  AgentStore(this.api);
  String path(Json a) => 'agents/${a["agent_id"]}';
  Future<List<Json>> list() async =>
      (await api.call('agents?subject=law') as List).cast<Json>();
  Future<List<Json>> versions(Json a) async =>
      (await api.call('${path(a)}/versions') as List).cast<Json>();
  Future<Json> read(Json a) async {
    final id = a['current_draft_version_id'] ?? a['published_version_id'];
    return (await api.call('${path(a)}/versions/$id'))['spec'];
  }

  Future<Json> draft(Json? a, Json spec, {String? sourceProgress}) async {
    final create = sourceProgress == null
        ? 'agents'
        : 'agents?source_progress=${Uri.encodeQueryComponent(sourceProgress)}';
    final body = cloneMap(spec)..remove('schema_version');
    return await api.call(a == null ? create : path(a),
        method: a == null ? 'POST' : 'PATCH',
        body: {
          ...body,
          'publish': false,
          if (a == null)
            'subject': 'law'
          else
            'expected_revision': a['revision']
        });
  }

  Future<Json> publish(Json a) async =>
      await api.call('${path(a)}/publish', body: {
        'expected_revision': a['revision'],
        'version_id': a['current_draft_version_id']
      });
  Future<Json> restore(Json a, Json version, {bool publish = false}) async =>
      await api.call('${path(a)}/versions/${version["version_id"]}/restore',
          body: {'expected_revision': a['revision'], 'publish': publish});
  Future<Json> diff(Json a, String before, String after) async =>
      await api.call('${path(a)}/versions/$after/diff?against=$before');
  Future<Json> copy(Json a, String name) async =>
      await api.call('${path(a)}/copy', body: {'name': name});
  Future<void> remove(Json a) async {
    await api.call(path(a), method: 'DELETE');
  }

  Future<Json> manifest(Json a) async =>
      await api.call('${path(a)}/share-preview');
  Future<Uint8List> export(
          Json a, Json manifest, Set<String> docs, bool image) =>
      api.bytes('${path(a)}/export', body: {
        'version_id': manifest['version_id'],
        if (image) 'background': manifest['background']['sha256'],
        'documents': {
          for (final doc in manifest['documents'])
            if (docs.contains(doc['name'])) doc['name']: doc['sha256']
        }
      });
  Future<Json> inspect(Uint8List bytes) =>
      api.upload('agents/import/preview', 'agent.zip', bytes);
  Future<Json> accept(Uint8List bytes, Json preview) =>
      api.upload('agents/import/confirm', 'agent.zip', bytes,
          fields: {'ticket': preview['ticket']});
}

// The version service stores only the spec. The separate progress endpoint
// owns undo history, with a different revision counter.
class StudioHistory {
  List<Json> entries = [];
  int cursor = -1;
  String? key;
  bool imported = false;
  int revision = 0;
  Json get selected => cloneMap(entries[cursor]);
  void push(Json snapshot) {
    entries.removeRange(cursor + 1, entries.length);
    entries.add(cloneMap(snapshot));
    if (entries.length > 20) entries.removeAt(0);
    cursor = entries.length - 1;
  }

  void load(String id, Json data) {
    key = id;
    imported = data['imported_version'] != null;
    revision = data['revision'];
    entries = (data['entries'] as List).cast<Json>().toList();
    cursor = data['cursor'];
  }

  Future<void> save(Api api, {bool copy = false, Json? origin}) async {
    final params = <String, String>{
      if (key != null && !copy) ...{'id': key!, 'revision': '$revision'},
      if (origin?['imported_version'] != null)
        'source_agent': origin!['agent_id']
      else if (imported && copy && key != null)
        'source_progress': key!,
    };
    final suffix =
        params.isEmpty ? '' : '?${Uri(queryParameters: params).query}';
    final result = await api.call('agents/teaching/progress$suffix',
        body: {'entries': entries, 'cursor': cursor});
    imported = imported || origin?['imported_version'] != null;
    key = result['id'];
    revision = result['revision'];
  }
}

const sourceKeys = {
  'index.html': 'entry_html',
  'styles.css': 'styles_css',
  'script.js': 'script_js'
};
String sourceOf(Json page, String path) {
  final files = page['files'];
  if (files is List && files.isNotEmpty)
    return files.where((f) => f['path'] == path).firstOrNull?['content'] ?? '';
  return page[sourceKeys[path]] ?? '';
}

void setSource(Json page, String path, String text) {
  final files = page['files'];
  if (files is List) {
    final file = files.where((f) => f['path'] == path).firstOrNull;
    if (file != null) {
      file['content'] = text;
    } else {
      files.add({'path': path, 'content': text});
    }
  } else {
    page[sourceKeys[path]!] = text;
  }
}
