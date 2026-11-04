<script setup lang="ts">
// 主布局：桌面侧栏 + 中小屏抽屉 + 顶栏 + 业务区。
// 抽屉断点和开关统一向侧栏提供，避免布局与键盘行为使用不同阈值。
import { ref, provide, computed, nextTick, onMounted, onUnmounted, watch } from 'vue'
import { Menu } from '@element-plus/icons-vue'
import AppSidebar from '@/components/layout/AppSidebar.vue'
import AppHeader from '@/components/layout/AppHeader.vue'

const collapsed = ref(false)
provide('sidebarCollapsed', collapsed)

const drawerMedia = window.matchMedia('(max-width: 1180px)')
const isDrawer = ref(drawerMedia.matches)
provide('sidebarDrawerMode', isDrawer)

const mobileOpen = ref(false)
provide('mobileSidebarOpen', mobileOpen)
const drawerOpen = computed(() => isDrawer.value && mobileOpen.value)
const sidebar = ref<InstanceType<typeof AppSidebar> | null>(null)
const menuButton = ref<HTMLButtonElement | null>(null)
let previousBodyOverflow: string | undefined

function syncDrawerMode() {
  const navigationHadFocus = sidebar.value?.$el.contains(document.activeElement)
  isDrawer.value = drawerMedia.matches
  if (!isDrawer.value) mobileOpen.value = false
  else if (navigationHadFocus && !mobileOpen.value) {
    nextTick(() => menuButton.value?.focus())
  }
}
onMounted(() => {
  drawerMedia.addEventListener('change', syncDrawerMode)
  window.addEventListener('keydown', onKeydown, true)
  window.addEventListener('focusin', onFocusin)
})
onUnmounted(() => {
  drawerMedia.removeEventListener('change', syncDrawerMode)
  window.removeEventListener('keydown', onKeydown, true)
  window.removeEventListener('focusin', onFocusin)
  restoreBodyScroll()
})

function toggleMobile() {
  mobileOpen.value = !mobileOpen.value
}

// 抽屉内部循环 Tab；Escape 与各关闭入口共享同一个开关。
function onKeydown(e: KeyboardEvent) {
  if (!drawerOpen.value) return
  if (e.key === 'Escape') {
    e.preventDefault()
    mobileOpen.value = false
    return
  }
  if (e.key !== 'Tab') return
  const panel = sidebar.value?.$el as HTMLElement | undefined
  if (!panel) return
  const focusable = Array.from(panel.querySelectorAll<HTMLElement>(
    'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
  )).filter(element => element.tabIndex >= 0 && element.getClientRects().length > 0
    && getComputedStyle(element).visibility !== 'hidden')
  const first = focusable[0]
  const last = focusable[focusable.length - 1]
  if (!first || !last) {
    e.preventDefault()
    panel.focus()
  } else if (e.shiftKey && (document.activeElement === first || !panel.contains(document.activeElement))) {
    e.preventDefault()
    last.focus()
  } else if (!e.shiftKey && (document.activeElement === last || !panel.contains(document.activeElement))) {
    e.preventDefault()
    first.focus()
  }
}

function onFocusin(e: FocusEvent) {
  if (drawerOpen.value && !sidebar.value?.$el.contains(e.target)) {
    void sidebar.value?.focusNavigation()
  }
}

function restoreBodyScroll() {
  if (previousBodyOverflow === undefined) return
  document.body.style.overflow = previousBodyOverflow
  previousBodyOverflow = undefined
}

watch(drawerOpen, async (open) => {
  if (open) {
    previousBodyOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
  } else {
    restoreBodyScroll()
  }
  await nextTick()
  if (open && drawerOpen.value) await sidebar.value?.focusNavigation()
  else if (!drawerOpen.value && isDrawer.value) menuButton.value?.focus()
})

const shellColumns = computed(() => isDrawer.value
  ? 'minmax(0, 1fr)'
  : `${collapsed.value ? '64px' : '264px'} minmax(0, 1fr)`)
</script>

<template>
  <div class="app-shell">
    <!-- 移动端遮罩：点击关闭侧栏 -->
    <Transition name="backdrop-fade">
      <div
        v-if="drawerOpen"
        class="mobile-backdrop"
        @click="mobileOpen = false"
      />
    </Transition>

    <!-- inert：移动端侧栏关闭时整体设为不可交互，一行覆盖所有后代元素（包括 UserSwitcher 等固定 tabindex 的元素） -->
    <AppSidebar
      ref="sidebar"
      id="app-sidebar"
      class="shell-side"
      :class="{ 'mobile-open': drawerOpen, 'mobile-mode': isDrawer }"
      :inert="(isDrawer && !mobileOpen) ? true : undefined"
      :role="isDrawer ? 'dialog' : undefined"
      :aria-modal="drawerOpen ? true : undefined"
      aria-label="主导航"
      tabindex="-1"
    />

    <div class="shell-main" :inert="drawerOpen ? true : undefined">
      <AppHeader>
        <!-- 移动端汉堡按钮，注入到 header actions 插槽 -->
        <button
          v-if="isDrawer"
          ref="menuButton"
          type="button"
          class="hamburger-btn"
          aria-label="打开导航菜单"
          :aria-expanded="mobileOpen"
          aria-controls="app-sidebar"
          @click="toggleMobile"
        >
          <el-icon :size="20"><Menu /></el-icon>
        </button>
      </AppHeader>
      <main class="shell-content">
        <div class="content-inner">
          <router-view v-slot="{ Component }">
            <component :is="Component" />
          </router-view>
        </div>
      </main>
    </div>
  </div>
</template>

<style scoped>
.app-shell {
  display: grid;
  grid-template-columns: v-bind(shellColumns);
  height: 100vh;
  height: 100dvh;
  overflow: hidden;
  transition: grid-template-columns 0.25s ease;
}
.shell-side {
  overflow: hidden;
}
.shell-main {
  display: flex;
  flex-direction: column;
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}
.shell-content {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 20px 28px 32px;
}

/* 超宽屏内容区 max-width，防止 2560px 下留白过大 */
.content-inner {
  max-width: 1600px;
  margin: 0 auto;
  width: 100%;
}

/* ── 移动端 overlay 模式 ── */
/* 侧栏固定定位，默认左移隐藏 */
.shell-side.mobile-mode {
  position: fixed;
  top: 0;
  left: 0;
  height: 100vh;
  height: 100dvh;
  width: 264px !important;
  max-width: calc(100vw - 32px);
  z-index: 100;
  transform: translateX(-100%);
  transition: transform 0.25s var(--ease);
  box-shadow: none;
}
.shell-side.mobile-mode.mobile-open {
  transform: translateX(0);
  box-shadow: var(--shadow);
}

/* 遮罩层 */
.mobile-backdrop {
  position: fixed;
  inset: 0;
  z-index: 99;
  background: var(--overlay-mask);
}
.backdrop-fade-enter-active,
.backdrop-fade-leave-active {
  transition: opacity 0.2s ease;
}
.backdrop-fade-enter-from,
.backdrop-fade-leave-to {
  opacity: 0;
}

/* 汉堡按钮 */
.hamburger-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  min-width: 40px;
  min-height: 40px;
  padding: 6px 8px;
  background: none;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  color: var(--ivory);
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}
.hamburger-btn:hover {
  background: var(--brass-soft);
  color: var(--brass);
}

@media (max-width: 1180px) {
  .shell-content {
    padding: 18px 20px 28px;
  }
}

/* 移动端（≤768px） */
@media (max-width: 768px) {
  .shell-content {
    padding: 14px 16px 24px;
  }
}
</style>
