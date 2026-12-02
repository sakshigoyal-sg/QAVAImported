import { expect, type Page } from '@playwright/test';

export class StudioPage {
  constructor(private readonly page: Page) {}

  get body() {
    return this.page.locator('#st-body');
  }

  get heading() {
    return this.body.getByRole('heading', { level: 1 }).first();
  }

  railLink(area: string) {
    return this.page.getByRole('navigation', { name: 'Automation Studio', exact: true })
      .locator(`a[data-area="${area}"]`);
  }

  async open(projectId: number) {
    await this.page.evaluate(async () => {
      navigateTo('automation-studio');
      await stInit();
    });
    await expect(this.page.locator(`#st-project option[value="${projectId}"]`),
      `Seed project ${projectId} and give the smoke user access before opening Studio.`).toHaveCount(1);
    await this.page.evaluate((id) => stSetProject(String(id)), projectId);
    await this.waitForRenderedArea();
  }

  async waitForRenderedArea() {
    await expect(this.body.locator('h1, h2, .st-empty').first()).toBeVisible({ timeout: 20_000 });
    await expect(this.body).not.toHaveText(/^\s*Loading…\s*$/);
  }

  async openArea(area: string) {
    await this.railLink(area).click();
    await this.waitForRenderedArea();
  }

  async expectHeading(text: string) {
    await expect(this.heading).toContainText(text, { timeout: 20_000 });
  }
}
