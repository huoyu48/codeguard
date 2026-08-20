"""审查深度路由与测试上下文提取测试。"""
from app.agent.routing import choose_review_route, related_source_paths


def test_small_frontend_change_uses_one_code_reviewer():
    diff = """diff --git a/web/src/App.vue b/web/src/App.vue
+++ b/web/src/App.vue
@@ -1 +1 @@
-<span>旧文案</span>
+<span>新文案</span>
"""

    route = choose_review_route(diff)

    assert route.mode == "simple"
    assert route.reviewers == ("code",)


def test_sensitive_payment_change_adds_security_review():
    diff = """diff --git a/app/payment/service.py b/app/payment/service.py
+++ b/app/payment/service.py
@@ -1 +1 @@
+def pay(): pass
"""

    route = choose_review_route(diff)

    assert route.mode == "sensitive"
    assert route.reviewers == ("code", "security")


def test_test_only_change_loads_referenced_java_production_class():
    diff = """diff --git a/src/test/java/com/orderflow/order/OrderPromotionSelectionTest.java b/src/test/java/com/orderflow/order/OrderPromotionSelectionTest.java
+++ b/src/test/java/com/orderflow/order/OrderPromotionSelectionTest.java
+package com.orderflow.order;
+assertThat(OrderServiceImpl.chooseBestPromotion(promotions, 349_900L, now)).isSameAs(full200);
"""

    route = choose_review_route(diff)

    assert route.mode == "test"
    assert related_source_paths(diff) == ["src/main/java/com/orderflow/order/OrderServiceImpl.java"]
