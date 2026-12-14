import { createRouter, createWebHashHistory } from "vue-router";
import HomeView from "@/views/HomeView.vue";
import WizardView from "@/views/WizardView.vue";
import TasksView from "@/views/TasksView.vue";
import ResultView from "@/views/ResultView.vue";

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: "/", name: "home", component: HomeView, meta: { title: "工作台首页" } },
    { path: "/wizard", name: "wizard", component: WizardView, meta: { title: "新建监测任务" } },
    { path: "/tasks", name: "tasks", component: TasksView, meta: { title: "任务队列与历史" } },
    { path: "/results/:taskId?", name: "results", component: ResultView, meta: { title: "成果查看与导出" } },
  ],
});

export default router;
