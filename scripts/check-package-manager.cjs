if (!(process.env.npm_config_user_agent || "").startsWith("pnpm/")) {
  console.error("Use pnpm install to install this workspace's dependencies.");
  process.exitCode = 1;
}
