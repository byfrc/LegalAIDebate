import 'package:flutter_test/flutter_test.dart';
import 'package:legalai_lab/agent_store.dart';

void main() {
  test('editing v2 leaves the legacy format and unrelated fields intact', () {
    final page = <String, dynamic>{
      'entry_html': '<main>旧版</main>',
      'styles_css': '/* 甲 */\r\n',
      'script_js': '原文',
      'actions': [
        {'id': 'my-action'}
      ],
    };
    final expected = cloneMap(page)..['script_js'] = '更新';
    expect(sourceOf(page, 'index.html'), page['entry_html']);
    setSource(page, 'script.js', '更新');
    expect(page, expected);
  });
  test('file sources take precedence and edits preserve other files', () {
    final page = <String, dynamic>{
      'entry_html': 'older',
      'script_js': 'stale',
      'files': [
        {'path': 'index.html', 'content': 'current'},
        {'path': 'styles.css', 'content': '原文\r\n'},
        {'path': 'extra.js', 'content': 'custom();\n'},
      ],
    };
    final expected = cloneMap(page);
    expected['files'][0]['content'] = 'new';
    expected['files'].add({'path': 'script.js', 'content': 'ok();'});
    expect(sourceOf(page, 'index.html'), 'current');
    expect(sourceOf(page, 'script.js'), isEmpty);
    setSource(page, 'index.html', 'new');
    setSource(page, 'script.js', 'ok();');
    expect(page, expected);
  });
  test('history snapshots isolate mutable source and drop the redo branch', () {
    final history = StudioHistory();
    final edit = <String, dynamic>{'workspace': <String, dynamic>{}};
    for (var i = 0; i <= 20; i++) {
      edit['workspace']['step'] = i;
      history.push(edit);
    }
    expect(history.entries, hasLength(20));
    expect(history.entries.first['workspace']['step'], 1);
    expect(history.cursor, 19);
    history.cursor -= 2;
    final branch = history.selected;
    branch['workspace']['step'] = 42;
    expect(history.selected['workspace']['step'], 18);
    history.push(branch);
    expect(history.entries, hasLength(19));
    expect(history.cursor, 18);
    expect(history.selected['workspace']['step'], 42);
  });
  test('reopening progress restores its origin, revision and selection', () {
    final history = StudioHistory()
      ..load('p', {
        'imported_version': 'original',
        'revision': 7,
        'entries': [
          {'step': 1},
          {'step': 2}
        ],
        'cursor': 0,
      });
    expect(history.imported, isTrue);
    expect(history.revision, 7);
    expect(history.selected['step'], 1);
    history.load('q', {
      'revision': 1,
      'entries': [
        {'step': 3}
      ],
      'cursor': 0
    });
    expect(history.imported, isFalse);
    expect(history.key, 'q');
  });
}
