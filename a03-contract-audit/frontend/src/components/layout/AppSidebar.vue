<script setup lang="ts">
// 侧栏：品牌印章徽标 + 导航（按角色过滤）+ OpenClaw 状态 + 用户卡片 + 折叠按钮。
// collapsed 由 MainLayout 通过 provide 注入，双方共享同一个 ref。
import { computed, inject, nextTick, onMounted, ref, watch, type Ref } from 'vue'
import { Close, Expand, Fold } from '@element-plus/icons-vue'
import { useRoute } from 'vue-router'
import { NAV_ITEMS } from '@/config/nav'
import { useAuthStore } from '@/stores/auth'
import OpenClawBadge from './OpenClawBadge.vue'
import UserSwitcher from './UserSwitcher.vue'

const route = useRoute()
const auth = useAuthStore()

// 折叠状态：由 MainLayout 注入；fallback 为本地 ref（防止脱离 layout 独用时报错）
const collapsed = inject<Ref<boolean>>('sidebarCollapsed', ref(false))
const mobileOpen = inject<Ref<boolean>>('mobileSidebarOpen', ref(false))
const isDrawer = inject<Ref<boolean>>('sidebarDrawerMode', ref(false))
const effectiveCollapsed = computed(() => collapsed.value && !isDrawer.value)
const sidebarElement = ref<HTMLElement | null>(null)

function toggleCollapse() {
  collapsed.value = !collapsed.value
}

// 按真实登录角色过滤菜单（RBAC）
const menuItems = computed(() => NAV_ITEMS.filter((n) => auth.hasRole(n.roles)))
const activeIndex = computed(() => route.path)

// ── 无障碍：roving tabindex + 移动端状态联动 ──
// el-menu-item 默认 tabindex=-1，Tab 键完全跳过侧栏。
// 策略：激活项设 0（Tab 可达）；移动端侧栏关闭时全部设 -1（防止 Tab 聚焦屏外元素）。
// 等待菜单 DOM 更新后再应用，查询范围限制在本组件。
async function applyRovingTabindex(focusActive = false) {
  await nextTick()
  const items = Array.from(sidebarElement.value?.querySelectorAll<HTMLElement>('.el-menu-item') ?? [])
  if (!items.length) return
  if (isDrawer.value && !mobileOpen.value) {
    items.forEach(element => element.setAttribute('tabindex', '-1'))
    return
  }
  const activeElement = items.find(element => element.classList.contains('is-active')) ?? items[0]
  items.forEach(element => element.setAttribute('tabindex', element === activeElement ? '0' : '-1'))
  if (focusActive) activeElement.focus()
}

function closeDrawer() {
  if (isDrawer.value) mobileOpen.value = false
}

function focusNavigation() {
  return applyRovingTabindex(true)
}

defineExpose({ focusNavigation })
onMounted(() => applyRovingTabindex())
watch(() => route.fullPath, () => {
  closeDrawer()
  void applyRovingTabindex()
})
watch([effectiveCollapsed, mobileOpen, isDrawer, menuItems], () => applyRovingTabindex())
</script>

<template>
  <aside ref="sidebarElement" class="sidebar" :class="{ 'is-collapsed': effectiveCollapsed }">
    <!-- 品牌区 -->
    <div class="brand">
      <span class="brand-mark seal-badge">契</span>
      <div v-if="!effectiveCollapsed" class="brand-txt">
        <b>契鉴</b>
        <small>CONTRACT REVIEW</small>
      </div>
      <button v-if="isDrawer" class="drawer-close" type="button" aria-label="关闭导航菜单" @click="closeDrawer">
        <el-icon :size="20"><Close /></el-icon>
      </button>
    </div>

    <!-- 导航菜单：collapse 模式下只显示图标，悬停 tooltip 显示标签 -->
    <el-menu
      :default-active="activeIndex"
      :collapse="effectiveCollapsed"
      :collapse-transition="true"
      router
      class="nav"
      aria-label="业务导航"
      @select="closeDrawer"
    >
      <template v-for="item in menuItems" :key="item.index">
      <li v-if="item.group && !effectiveCollapsed" class="nav-group" role="presentation">{{ item.group }}</li>
      <el-menu-item :index="item.index">
        <el-icon><component :is="item.icon" /></el-icon>
        <template #title>{{ item.label }}</template>
      </el-menu-item>
      </template>
    </el-menu>

    <!-- 底部：折叠按钮 + 状态 + 用户卡片（折叠时只保留折叠按钮） -->
    <div class="sidebar-foot">
      <template v-if="!effectiveCollapsed">
        <OpenClawBadge />
        <UserSwitcher :teleported="!isDrawer" />
      </template>
      <button
        v-if="!isDrawer"
        class="collapse-btn"
        :title="collapsed ? '展开侧栏' : '收起侧栏'"
        :aria-label="collapsed ? '展开侧栏' : '收起侧栏'"
        @click="toggleCollapse"
      >
        <el-icon>
          <Expand v-if="collapsed" />
          <Fold v-else />
        </el-icon>
      </button>
    </div>
  </aside>
</template>

<style scoped>
.nav-group { list-style:none; color:var(--muted); font:500 12px/1.5 var(--sans); padding:16px 20px 6px; }
.sidebar {
  display: grid;
  grid-template-rows: auto minmax(0, 1fr) auto;
  min-height: 0;
  height: 100%;
  background: var(--ink-2);
  border-right: 1px solid var(--line);
  /* 折叠动画期间不裁剪 tooltip */
  overflow: visible;
  transition: width 0.25s ease;
}

/* 品牌区 */
.brand {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 72px;
  padding: 14px 18px 12px;
  border-bottom: 1px solid var(--line);
  overflow: hidden;
  white-space: nowrap;
}
.brand-mark {
  font-size: 20px;
  flex: none;
}
.brand-txt {
  display: flex;
  flex-direction: column;
  line-height: 1.3;
}
.brand-txt b {
  font-family: var(--serif);
  font-size: 18px;
  color: var(--ivory);
}
.brand-txt small {
  font-size: 10px;
  letter-spacing: 0;
  color: var(--muted);
  font-family: var(--mono);
}
.drawer-close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: 40px;
  height: 40px;
  margin-left: auto;
  padding: 0;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  background: transparent;
  color: var(--ivory);
  cursor: pointer;
}
.drawer-close:hover {
  background: var(--brass-soft);
  color: var(--brass);
}

/* 导航 */
.nav {
  padding: 12px 8px;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  /* 必须覆盖 el-menu 默认边框 */
  border-right: none !important;
}
.nav .el-menu-item {
  border-radius: var(--r-sm);
  margin-bottom: 2px;
  height: 40px;
  line-height: 40px;
}

/* 折叠态：菜单居中，padding 缩小 */
.is-collapsed .nav {
  padding: 10px 4px;
}
.is-collapsed .brand {
  justify-content: center;
  padding: 20px 0 16px;
}

/* 底部区域 */
.sidebar-foot {
  padding-top: 6px;
  border-top: 1px solid var(--line);
}

/* 折叠/展开按钮 */
.collapse-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 34px;
  background: none;
  border: none;
  border-top: 1px solid var(--line);
  color: var(--muted);
  cursor: pointer;
  transition: color 0.2s var(--ease), background 0.2s var(--ease);
  font-size: 15px;
}
.collapse-btn:hover {
  color: var(--brass);
  background: var(--ink-3);
}
</style>
