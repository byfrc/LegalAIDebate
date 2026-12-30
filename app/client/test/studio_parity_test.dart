import 'package:flutter_test/flutter_test.dart';
import 'package:legalai_lab/agent_store.dart';
import 'package:legalai_lab/desktop.dart';

void main() {
  test('single round judge from creation and comparison requests', () {
    expect(
        isDebateVerdict(
            '为我制作一个辩论赛法官，工作台左侧输入正方辩词，右侧输入反方辩词，中间输入辩题，下方输出哪方辩词更好并解释原因'),
        isTrue);
    expect(isDebateVerdict('做一个辩论赛裁判，比较双方辩词并说明理由。'), isTrue);
  });
  test('a comparison alone or additional features must use the general editor',
      () {
    expect(isDebateVerdict('比较双方辩词，分析论证缺口'), isFalse);
    for (final extra in [
      '多轮',
      '左侧输入反方，右侧输入正方',
      '评分',
      '只修改标题',
      '给出倒计时',
      '上传文件',
      '自定义布局',
      '不要裁判'
    ]) {
      expect(isDebateVerdict('辩论赛裁判，比较双方辩词并说明胜负原因，$extra'), isFalse,
          reason: extra);
    }
  });
  test('follow-up choice numbers expand only for complete in-range replies',
      () {
    final options = ['分析', '核对', '追问'];
    expect(expandStudioChoice('选第一项和第三项！', options), '分析，追问');
    expect(expandStudioChoice('1、2、1', options), '分析，核对');
    expect(expandStudioChoice('1、4', options), '1、4');
    expect(expandStudioChoice('1、2 再导出', options), '1、2 再导出');
  });
  final legacy = <String, dynamic>{
    'name': '原名',
    'instructions': '旧规则',
    'workspace': {
      'entry_html': '<p>旧页面</p>',
      'actions': [
        {'kind': 'generate_text', 'id': 'ask'}
      ],
      'required_capabilities': ['generate_text', 'ask', 'external']
    }
  };
  final current = <String, dynamic>{
    'schema_version': 3,
    'name': '新名',
    'instructions': '新规则',
    'workspace': {
      'files': [
        {'path': 'script.js', 'content': '// user script'}
      ]
    }
  };
  test(
      'partial acceptance preserves legacy page, actions and missing schema marker',
      () {
    final next = applyStudioChanges(legacy, current, {'name'});
    expect(next, {...legacy, 'name': '新名'});
    next['workspace']['actions'].clear();
    expect(legacy['workspace']['actions'], hasLength(1));
  });
  test('adopting the page carries its schema marker both ways', () {
    final next = applyStudioChanges(legacy, current, {'workspace'});
    expect(next['schema_version'], 3);
    expect(next['workspace'], current['workspace']);
    expect(applyStudioChanges(next, legacy, {'workspace'}), legacy);
  });
  test(
      'ignores map key order but preserves workflow order and script whitespace',
      () {
    expect(
        studioChanges(legacy, {
          'workspace': Map.fromEntries(
              (legacy['workspace'] as Map).entries.toList().reversed),
          'name': '原名',
          'instructions': '旧规则'
        }),
        isEmpty);
    final after = cloneMap(current);
    after['workspace']['files'][0]['content'] += ' ';
    expect(studioChanges(current, after), ['workspace']);
    expect(
        studioChanges({
          'workflow': ['x', 'y']
        }, {
          'workflow': ['y', 'x']
        }),
        ['workflow']);
  });
  test('old required list may include connected action IDs or kinds', () {
    expect(missingCapabilities(legacy['workspace']), ['external']);
    expect(
        missingCapabilities({
          ...legacy['workspace'] as Map<String, dynamic>,
          'capabilities': []
        }),
        ['generate_text', 'ask', 'external']);
    expect(legacy['workspace']['required_capabilities'], hasLength(3));
  });
}
