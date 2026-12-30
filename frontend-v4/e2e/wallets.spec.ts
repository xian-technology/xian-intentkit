import { expect, test } from "@playwright/test";
import { open } from "./support";

test("wallet creation uses the chosen deployment profile", async ({ page, baseURL }) => {
  const unmatched = await open(page, baseURL, "/wallets", "Crypto Wallets");
  const requests: string[] = [];
  await page.route("**/wallets", (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    requests.push(route.request().postDataJSON().default_network_id);
    return route.fulfill({ json: {} });
  });
  await page.getByRole("button", { name: "New Wallet" }).click();
  await page.getByLabel("Name", { exact: true }).fill("Lab");
  await page.getByLabel("Provider", { exact: true }).selectOption("xian");
  const network = page.getByLabel("Default Network");
  await expect(network.locator("option")).toHaveText(["Choose a network", "xian-lab-2", "xian-lab-east"]);
  const create = page.getByRole("button", { name: "Create", exact: true });
  await expect(create).toBeDisabled();
  await network.selectOption("xian-lab-east");
  await create.click();
  await expect(create).toBeHidden();
  expect(requests).toEqual(["xian-lab-east"]);
  expect(unmatched).toEqual([]);
});

test("no configured profiles leaves other providers available", async ({ page, baseURL }) => {
  await open(page, baseURL, "/wallets", "Crypto Wallets");
  await page.route("**/metadata/xian-networks", (route) => route.fulfill({ json: [] }));
  await page.getByRole("button", { name: "New Wallet" }).click();
  const provider = page.getByLabel("Provider", { exact: true });
  await expect(provider.getByRole("option", { name: "No Xian networks configured" })).toBeDisabled();
  await expect(provider).toHaveValue("cdp");
});
