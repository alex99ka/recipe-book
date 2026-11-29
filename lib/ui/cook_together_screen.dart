import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../core/i18n.dart';
import '../core/wake_lock.dart';
import '../recipes/api.dart';
import '../recipes/cook_plan.dart';
import 'recipe_widgets.dart';
import 'skeleton.dart';

/// ADHD mode, step one: tick the recipes to make now (this week's first).
class CookPickScreen extends StatefulWidget {
  const CookPickScreen(this.recipes, {super.key});
  final List<Summary> recipes;

  @override
  State<CookPickScreen> createState() => _CookPickScreenState();
}

class _CookPickScreenState extends State<CookPickScreen> {
  final _picked = <String>{};
  String _q = '';

  @override
  Widget build(BuildContext context) {
    final list = [...widget.recipes]
      ..sort(
        (a, b) => (b.plannedAt != null ? 1 : 0).compareTo(
          a.plannedAt != null ? 1 : 0,
        ),
      );
    final shown = _q.isEmpty
        ? list
        : list.where((r) => r.title.toLowerCase().contains(_q)).toList();
    return Scaffold(
      appBar: AppBar(title: Text(t('מה מבשלים?'))),
      floatingActionButton: _picked.isEmpty
          ? null
          : FloatingActionButton.extended(
              icon: const Icon(Icons.play_arrow),
              label: Text(t('מתחילים ({0})', [_picked.length])),
              onPressed: () => Navigator.pushReplacement(
                context,
                MaterialPageRoute<void>(
                  builder: (_) => CookTogetherScreen([
                    for (final r in list)
                      if (_picked.contains(r.id)) r.id,
                  ]),
                ),
              ),
            ),
      body: ListView(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
            child: Text(
              t(
                'בוחרים מתכון אחד או כמה. מקבלים רשימה אחת של צעדים קטנים, עם חיתוך מראש ושטיפת כלים בדרך.',
              ),
              style: TextStyle(
                color: Theme.of(context).colorScheme.onSurfaceVariant,
              ),
            ),
          ),
          Padding(
            padding: const EdgeInsets.all(16),
            child: TextField(
              decoration: InputDecoration(
                prefixIcon: const Icon(Icons.search),
                hintText: t('חיפוש מתכון'),
              ),
              onChanged: (v) => setState(() => _q = v.trim().toLowerCase()),
            ),
          ),
          for (final r in shown)
            CheckboxListTile(
              value: _picked.contains(r.id),
              onChanged: (on) => setState(
                () => on! ? _picked.add(r.id) : _picked.remove(r.id),
              ),
              secondary: ClipRRect(
                borderRadius: BorderRadius.circular(6),
                child: NetImage(r.image, width: 48, height: 48),
              ),
              title: Text(r.title),
              subtitle: r.plannedAt != null
                  ? Text(t('רוצים להכין השבוע'))
                  : null,
            ),
          const SizedBox(height: 88),
        ],
      ),
    );
  }
}

/// ADHD mode, step two: one checklist for all of them. Ticks are kept on the
/// device, so leaving the screen (or the phone locking) loses nothing.
class CookTogetherScreen extends StatefulWidget {
  const CookTogetherScreen(this.ids, {super.key});
  final List<String> ids;

  @override
  State<CookTogetherScreen> createState() => _CookTogetherScreenState();
}

class _CookTogetherScreenState extends State<CookTogetherScreen> {
  List<Recipe>? _recipes;
  Object? _error;
  List<CookStage> _plan = [];
  Set<String> _done = {};
  bool _ninja = false;

  String get _key => 'cook.${[...widget.ids]..sort()}';

  @override
  void initState() {
    super.initState();
    setCookingMode(true).ignore(); // the screen stays on while cooking
    _load();
  }

  @override
  void dispose() {
    setCookingMode(false).ignore();
    super.dispose();
  }

  Future<void> _load() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final recipes = await Future.wait(widget.ids.map(Api.recipe));
      if (!mounted) return;
      setState(() {
        _recipes = recipes;
        _ninja = prefs.getBool('cook.ninja') ?? false;
        _done = (prefs.getStringList(_key) ?? const []).toSet();
        _error = null;
        _build();
      });
    } catch (e) {
      if (mounted) setState(() => _error = e);
    }
  }

  void _build() => _plan = cookPlan([
    for (final r in _recipes!)
      CookRecipe(
        r.title,
        [for (final p in r.prices) p.line],
        r.steps,
        totalTime: r.totalTime,
      ),
  ], ninja: _ninja);

  Future<void> _save() async => (await SharedPreferences.getInstance())
      .setStringList(_key, _done.toList());

  void _tick(String id, bool on) {
    setState(() => on ? _done.add(id) : _done.remove(id));
    _save();
  }

  Future<void> _setNinja(bool on) async {
    setState(() {
      _ninja = on;
      _done = {}; // the steps changed
      _build();
    });
    (await SharedPreferences.getInstance()).setBool('cook.ninja', on);
    _save();
  }

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final muted = Theme.of(context).colorScheme.onSurfaceVariant;
    final total = _plan.fold(0, (a, s) => a + s.steps.length);
    final done = _done.length.clamp(0, total);
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.ids.length > 1 ? t('מבשלים יחד') : t('צעד אחר צעד')),
        actions: [
          IconButton(
            tooltip: t('מתחילים מחדש'),
            icon: const Icon(Icons.restart_alt),
            onPressed: _done.isEmpty
                ? null
                : () {
                    setState(() => _done = {});
                    _save();
                  },
          ),
        ],
      ),
      body: _error != null
          ? Center(child: LoadError(_error!, retry: _load))
          : _recipes == null
          ? const SkeletonList()
          : ListView(
              padding: const EdgeInsets.only(bottom: 32),
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 16, 16, 4),
                  child: Text(
                    _recipes!.map((r) => r.title).join(' + '),
                    style: text.titleMedium,
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 16),
                  child: Text(
                    t('{0}/{1} · מסמנים כל צעד שסיימת, ולא צריך לזכור כלום', [
                      done,
                      total,
                    ]),
                    style: TextStyle(color: muted),
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
                  child: LinearProgressIndicator(
                    value: total == 0 ? 0 : done / total,
                  ),
                ),
                SwitchListTile(
                  title: Text(t('אין תנור, יש נינג׳ה')),
                  subtitle: Text(t('אפייה ב־BAKE, עם הדגשים שלה')),
                  value: _ninja,
                  onChanged: _setNinja,
                ),
                if (done == total && total > 0)
                  Padding(
                    padding: const EdgeInsets.all(16),
                    child: Text(
                      t('הכול מוכן והמטבח נקי. בתיאבון! ❤️'),
                      style: text.titleLarge,
                      textAlign: TextAlign.center,
                    ),
                  ),
                for (final (si, s) in _plan.indexed) ...[
                  Padding(
                    padding: const EdgeInsets.fromLTRB(16, 20, 16, 4),
                    child: Text(
                      t('שלב {0} · {1}', [si + 1, s.title]),
                      style: text.titleMedium,
                    ),
                  ),
                  for (final (i, step) in s.steps.indexed)
                    CheckboxListTile(
                      controlAffinity: ListTileControlAffinity.leading,
                      dense: true,
                      value: _done.contains('$si.$i'),
                      onChanged: (on) => _tick('$si.$i', on!),
                      title: Text(
                        step,
                        style: _done.contains('$si.$i')
                            ? TextStyle(
                                decoration: TextDecoration.lineThrough,
                                color: muted,
                              )
                            : null,
                      ),
                    ),
                ],
              ],
            ),
    );
  }
}
