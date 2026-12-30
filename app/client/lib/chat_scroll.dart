part of 'desktop.dart';

/// Smooth discrete desktop wheel ticks without changing trackpad gestures,
/// scrollbar dragging or accessibility scroll actions.
class ChatScrollController extends ScrollController {
  bool reduceMotion = false;

  @override
  ScrollPosition createScrollPosition(ScrollPhysics physics,
          ScrollContext context, ScrollPosition? oldPosition) =>
      _WheelPosition(
          physics: physics,
          context: context,
          oldPosition: oldPosition,
          controller: this);

  _WheelPosition get _view => position as _WheelPosition;

  bool get following =>
      hasClients &&
      (_view.tracking ||
          (!position.isScrollingNotifier.value && position.extentAfter < 2));

  // Run after layout, once the new text has changed the scroll extent.
  void revealBottom({required bool follow, required double? previous}) {
    if (!hasClients) return;
    final view = _view;
    if (follow &&
        !view.tracking &&
        (view.isScrollingNotifier.value ||
            previous != offset && view.extentAfter > 1)) return;
    final end = view.maxScrollExtent;
    if (end == offset) {
      if (!follow && view.isScrollingNotifier.value) view.goIdle();
      return;
    }
    if (follow &&
        !reduceMotion &&
        (end - offset).abs() < view.viewportDimension) {
      view.track(end);
    } else {
      jumpTo(end);
    }
  }
}

class _WheelPosition extends ScrollPositionWithSingleContext {
  _WheelPosition(
      {required super.physics,
      required super.context,
      super.oldPosition,
      required this.controller});
  final ChatScrollController controller;
  ScrollActivity? _followActivity;
  bool get tracking => _followActivity != null && activity == _followActivity;

  void track(double end) {
    animateTo(end,
        duration: const Duration(milliseconds: 80), curve: Curves.easeOut);
    _followActivity = activity;
  }

  @override
  void beginActivity(ScrollActivity? nextActivity) {
    _followActivity = null;
    super.beginActivity(nextActivity);
  }

  @override
  void pointerScroll(double delta) {
    final active = activity;
    if (delta == 0 ||
        controller.reduceMotion ||
        (delta.abs() < 8 && active is! _WheelActivity)) {
      super.pointerScroll(delta);
      return;
    }
    if (active is _WheelActivity) {
      active.addDelta(delta);
    } else {
      beginActivity(_WheelActivity(this, delta));
    }
  }
}

/// One ticker for the entire wheel gesture. Each notch moves the destination
/// without discarding the current velocity or scheduling a new first frame.
class _WheelActivity extends ScrollActivity {
  _WheelActivity(_WheelPosition position, double delta)
      : target = position.pixels,
        super(position) {
    addDelta(delta);
    _ticker = position.context.vsync.createTicker(_tick)..start();
  }

  static const _spring =
      SpringDescription(mass: 1, stiffness: 1600, damping: 80);
  late final Ticker _ticker;
  late ScrollSpringSimulation _motion;
  Duration _elapsed = Duration.zero, _retargeted = Duration.zero;
  double target;
  double _velocity = 0;

  @override
  bool get shouldIgnorePointer => false;
  @override
  bool get isScrolling => true;
  @override
  double get velocity => _velocity;

  void addDelta(double delta) {
    final view = delegate as _WheelPosition;
    final current = view.pixels;
    if ((target - current) * delta <= 0) {
      target = current;
      _velocity = 0;
    }
    target = (target + delta)
        .clamp(view.minScrollExtent, view.maxScrollExtent)
        .toDouble();
    _retargeted = _elapsed;
    _motion = ScrollSpringSimulation(_spring, current, target, _velocity,
        tolerance: const Tolerance(distance: .25, velocity: 10));
  }

  void _tick(Duration elapsed) {
    _elapsed = elapsed;
    final seconds =
        (elapsed - _retargeted).inMicroseconds / Duration.microsecondsPerSecond;
    _velocity = _motion.dx(seconds);
    if (delegate.setPixels(_motion.x(seconds)).abs() > .001 ||
        _motion.isDone(seconds)) {
      delegate.goBallistic(0);
    }
  }

  @override
  void dispose() {
    _ticker.dispose();
    super.dispose();
  }
}
