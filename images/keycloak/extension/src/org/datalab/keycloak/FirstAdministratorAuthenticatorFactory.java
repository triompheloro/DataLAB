// SPDX-License-Identifier: AGPL-3.0-or-later
package org.datalab.keycloak;

import java.nio.file.Path;
import java.util.List;
import org.keycloak.Config;
import org.keycloak.authentication.Authenticator;
import org.keycloak.authentication.AuthenticatorFactory;
import org.keycloak.models.AuthenticationExecutionModel.Requirement;
import org.keycloak.models.KeycloakSession;
import org.keycloak.models.KeycloakSessionFactory;
import org.keycloak.provider.ProviderConfigProperty;

/** Registers {@link FirstAdministratorAuthenticator} as `datalab-first-administrator`. */
public final class FirstAdministratorAuthenticatorFactory implements AuthenticatorFactory {

  public static final String ID = "datalab-first-administrator";
  static final String SETUP_FILE = "/run/secrets/datalab/setup_code";

  private Path setupFile = Path.of(SETUP_FILE);

  @Override
  public String getId() {
    return ID;
  }

  @Override
  public Authenticator create(KeycloakSession session) {
    return new FirstAdministratorAuthenticator(setupFile);
  }

  @Override
  public void init(Config.Scope config) {
    setupFile = Path.of(config.get("setupFile", SETUP_FILE));
  }

  @Override
  public void postInit(KeycloakSessionFactory factory) {}

  @Override
  public void close() {}

  @Override
  public String getDisplayType() {
    return "DataLab first administrator";
  }

  @Override
  public String getReferenceCategory() {
    return "datalab-setup";
  }

  @Override
  public boolean isConfigurable() {
    return false;
  }

  @Override
  public Requirement[] getRequirementChoices() {
    return new Requirement[] {Requirement.ALTERNATIVE, Requirement.DISABLED};
  }

  @Override
  public boolean isUserSetupAllowed() {
    return false;
  }

  @Override
  public String getHelpText() {
    return "Creates the first platform administrator with the installer's one-time setup code";
  }

  @Override
  public List<ProviderConfigProperty> getConfigProperties() {
    return List.of();
  }
}
