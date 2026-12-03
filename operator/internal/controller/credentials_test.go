package controller

import (
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/pem"
	"errors"
	"math/big"
	"testing"
	"time"

	tadossv1 "github.com/livewyer-ops/tadoss/operator/api/v1alpha1"
	corev1 "k8s.io/api/core/v1"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
	"k8s.io/utils/ptr"
	"sigs.k8s.io/controller-runtime/pkg/client"
	"sigs.k8s.io/controller-runtime/pkg/client/fake"
	"sigs.k8s.io/controller-runtime/pkg/client/interceptor"
)

func TestOAuthOnlyOmitsQueryTokenAndPreservesSecret(t *testing.T) {
	cr := instance()
	cr.Spec.Auth.TokenEnabled = ptr.To(false)
	cr.Spec.API.Env = map[string]string{"TADOSS_API_TOKEN": "stale-token", "TADOSS_API_TOKEN_FILE": "/old/token"}
	cr.Spec.API.EnvFrom = []corev1.EnvFromSource{{SecretRef: &corev1.SecretEnvSource{LocalObjectReference: corev1.LocalObjectReference{Name: "legacy-env"}}}}
	cr.Spec.Auth.OAuth2 = tadossv1.OAuth2Spec{Issuer: "https://auth.example/application/o/tadoss/", Audience: "tadoss", JWKSURI: "https://auth.example/jwks", ClientCredentialsSecret: "oauth-client"}
	cr.Spec.Backends.DB.ProvidedBy = tadossv1.ProviderExternal
	database := &corev1.Secret{ObjectMeta: metav1.ObjectMeta{Name: "database", Namespace: cr.Namespace}}
	token := &corev1.Secret{ObjectMeta: metav1.ObjectMeta{Name: cr.Name + suffixToken, Namespace: cr.Namespace}, Data: map[string][]byte{"token": []byte("retained")}}
	legacy := &corev1.Secret{ObjectMeta: metav1.ObjectMeta{Name: "legacy-env", Namespace: cr.Namespace}, Data: map[string][]byte{"TADOSS_API_TOKEN": []byte("stale-token")}}
	scheme := testScheme(t)
	r := &TadossReconciler{Client: fake.NewClientBuilder().WithScheme(scheme).WithObjects(database, token, legacy).Build(), Scheme: scheme}
	credentials, _, err := r.reconcileCredentials(context.Background(), cr, database)
	if err != nil || credentials == nil || credentials.token != nil || cr.Status.TokenSecret != "" {
		t.Fatalf("OAuth-only credentials: %v, %v", credentials, err)
	}
	if err := r.Get(context.Background(), client.ObjectKeyFromObject(token), &corev1.Secret{}); err != nil {
		t.Fatal("disabled token must be retained for rollback", err)
	}
	set := workloads(cr, database.Name, "", "revision")
	for _, deployment := range []corev1.PodTemplateSpec{set.Deployment.Spec.Template, set.Worker.Spec.Template} {
		for _, env := range deployment.Spec.Containers[0].Env {
			if ((env.Name == "TADOSS_API_TOKEN" || env.Name == "TADOSS_API_TOKEN_FILE") && (env.Value != "" || env.ValueFrom != nil)) || (env.ValueFrom != nil && env.ValueFrom.SecretKeyRef != nil && env.ValueFrom.SecretKeyRef.Name == "oauth-client") {
				t.Fatalf("client credentials leaked into workload: %s", env.Name)
			}
		}
	}
	for _, name := range []string{"TADOSS_API_TOKEN", "TADOSS_API_TOKEN_FILE"} {
		found := false
		for _, env := range set.Deployment.Spec.Template.Spec.Containers[0].Env {
			found = found || env.Name == name
		}
		if !found {
			t.Fatalf("disabled query authentication must override inherited %s", name)
		}
	}
}

func TestOptionalSecretLifecycleChangesWorkloadFingerprint(t *testing.T) {
	for _, source := range []string{"envFrom", "volume"} {
		t.Run(source, func(t *testing.T) {
			ctx, scheme := context.Background(), testScheme(t)
			cr := instance()
			cr.Spec.Backends.DB.ProvidedBy = tadossv1.ProviderExternal
			cr.Spec.Auth.TokenSecret = "token"
			if source == "envFrom" {
				cr.Spec.Worker.EnvFrom = []corev1.EnvFromSource{{SecretRef: &corev1.SecretEnvSource{LocalObjectReference: corev1.LocalObjectReference{Name: "settings"}, Optional: ptr.To(true)}}}
			} else {
				cr.Spec.API.Volumes = []corev1.Volume{{Name: "settings", VolumeSource: corev1.VolumeSource{Secret: &corev1.SecretVolumeSource{SecretName: "settings", Optional: ptr.To(true)}}}}
			}
			database := &corev1.Secret{ObjectMeta: metav1.ObjectMeta{Name: "db", Namespace: cr.Namespace}}
			token := &corev1.Secret{ObjectMeta: metav1.ObjectMeta{Name: "token", Namespace: cr.Namespace}, Data: map[string][]byte{"token": []byte("test-token")}}
			secret := &corev1.Secret{ObjectMeta: metav1.ObjectMeta{Name: "settings", Namespace: cr.Namespace}, Data: map[string][]byte{"setting": []byte("initial")}}
			r := &TadossReconciler{Client: fake.NewClientBuilder().WithScheme(scheme).WithStatusSubresource(cr).WithObjects(cr, database, token).WithIndex(&tadossv1.Tadoss{}, tadossReferenceIndex, tadossReferenceIndexValue).Build(), Scheme: scheme}
			fingerprint := func() string {
				t.Helper()
				credentials, _, err := r.reconcileCredentials(ctx, cr, database)
				if err != nil || credentials == nil {
					t.Fatalf("optional Secret blocked reconciliation: %v", err)
				}
				return referenceFingerprint(credentials.workloadReferences...)
			}
			absent := fingerprint()
			previous := absent
			for _, action := range []string{"create", "update", "delete"} {
				var err error
				switch action {
				case "create":
					err = r.Create(ctx, secret)
				case "update":
					secret.Data["setting"] = []byte("rotated")
					err = r.Update(ctx, secret)
				case "delete":
					err = r.Delete(ctx, secret)
				}
				if err != nil {
					t.Fatal(err)
				}
				metadata := &metav1.PartialObjectMetadata{ObjectMeta: secret.ObjectMeta}
				if requests := r.secretRequests(ctx, metadata); len(requests) != 1 || requests[0].NamespacedName != client.ObjectKeyFromObject(cr) {
					t.Errorf("%s did not enqueue the instance: %v", action, requests)
				}
				current := fingerprint()
				if current == previous {
					t.Errorf("%s did not change the workload fingerprint", action)
				}
				previous = current
			}
			if previous != absent {
				t.Fatal("deleted optional Secret must restore the absent fingerprint")
			}
		})
	}
}

func TestOAuth2CAGatesAndRollsWorkloads(t *testing.T) {
	ctx, scheme := context.Background(), testScheme(t)
	cr := instance()
	cr.Spec.Backends.DB.ProvidedBy = tadossv1.ProviderExternal
	cr.Spec.Auth.OAuth2 = tadossv1.OAuth2Spec{Issuer: "https://issuer.example", Audience: "tadoss", JWKSURI: "https://authentik-server.auth.svc/jwks/", CAConfigMap: &corev1.ConfigMapKeySelector{LocalObjectReference: corev1.LocalObjectReference{Name: "oauth-ca"}, Key: "ca.crt"}}
	database := &corev1.Secret{ObjectMeta: metav1.ObjectMeta{Name: "db", Namespace: cr.Namespace}}
	r := &TadossReconciler{Client: fake.NewClientBuilder().WithScheme(scheme).WithStatusSubresource(cr).WithObjects(cr, database).WithIndex(&tadossv1.Tadoss{}, tadossReferenceIndex, tadossReferenceIndexValue).Build(), Scheme: scheme}
	credentials := func() *credentials {
		t.Helper()
		result, _, err := r.reconcileCredentials(ctx, cr, database)
		if err != nil {
			t.Fatal(err)
		}
		return result
	}
	if credentials() != nil {
		t.Fatal("a missing OAuth2 CA ConfigMap must hold reconciliation")
	}
	ca := &corev1.ConfigMap{ObjectMeta: metav1.ObjectMeta{Name: "oauth-ca", Namespace: cr.Namespace}, Data: map[string]string{"other": "x"}}
	if err := r.Create(ctx, ca); err != nil {
		t.Fatal(err)
	}
	if credentials() != nil {
		t.Fatal("an OAuth2 CA ConfigMap without the selected key must hold reconciliation")
	}
	ca.Data["ca.crt"] = "not a certificate"
	if err := r.Update(ctx, ca); err != nil {
		t.Fatal(err)
	}
	if credentials() != nil {
		t.Fatal("an OAuth2 CA key without PEM certificates must hold reconciliation")
	}
	ca.Data["ca.crt"] = testCertificatePEM(t)
	if err := r.Update(ctx, ca); err != nil {
		t.Fatal(err)
	}
	first := referenceFingerprint(credentials().workloadReferences...)
	ca.Data["ca.crt"] = testCertificatePEM(t)
	if err := r.Update(ctx, ca); err != nil {
		t.Fatal(err)
	}
	if referenceFingerprint(credentials().workloadReferences...) == first {
		t.Fatal("rotating the OAuth2 CA must roll the workloads")
	}
}

func TestExternalDatabaseCARequiresPEMCertificates(t *testing.T) {
	ctx, scheme := context.Background(), testScheme(t)
	cr := instance()
	cr.Spec.Backends.DB.ProvidedBy = tadossv1.ProviderExternal
	cr.Spec.Backends.DB.External.CAConfigMap = &corev1.ConfigMapKeySelector{LocalObjectReference: corev1.LocalObjectReference{Name: "db-ca"}, Key: "root.pem"}
	database := &corev1.Secret{ObjectMeta: metav1.ObjectMeta{Name: "db", Namespace: cr.Namespace}}
	ca := &corev1.ConfigMap{ObjectMeta: metav1.ObjectMeta{Name: "db-ca", Namespace: cr.Namespace}, Data: map[string]string{"root.pem": "not a certificate"}}
	r := &TadossReconciler{Client: fake.NewClientBuilder().WithScheme(scheme).WithStatusSubresource(cr).WithObjects(cr, ca).Build(), Scheme: scheme}
	if credentials, _, err := r.reconcileCredentials(ctx, cr, database); err != nil || credentials != nil {
		t.Fatalf("a database CA key without PEM certificates must hold reconciliation: %v, %v", credentials != nil, err)
	}
	ca.Data["root.pem"] = testCertificatePEM(t)
	if err := r.Update(ctx, ca); err != nil {
		t.Fatal(err)
	}
	if credentials, _, err := r.reconcileCredentials(ctx, cr, database); err != nil || credentials == nil {
		t.Fatalf("a valid database CA must pass: %v, %v", credentials != nil, err)
	}
}

func TestCAReadErrorsAreReturnedNotReportedMissing(t *testing.T) {
	for name, configure := range map[string]func(*tadossv1.Tadoss){
		"managed database": func(cr *tadossv1.Tadoss) { cr.Spec.Backends.DB.ProvidedBy = tadossv1.ProviderManaged },
		"external database": func(cr *tadossv1.Tadoss) {
			cr.Spec.Backends.DB.ProvidedBy = tadossv1.ProviderExternal
			cr.Spec.Backends.DB.External.CAConfigMap = &corev1.ConfigMapKeySelector{LocalObjectReference: corev1.LocalObjectReference{Name: "db-ca"}, Key: "ca.crt"}
		},
		"OAuth2": func(cr *tadossv1.Tadoss) {
			cr.Spec.Backends.DB.ProvidedBy = tadossv1.ProviderExternal
			cr.Spec.Auth.OAuth2.CAConfigMap = &corev1.ConfigMapKeySelector{LocalObjectReference: corev1.LocalObjectReference{Name: "oauth-ca"}, Key: "ca.crt"}
		},
	} {
		t.Run(name, func(t *testing.T) {
			ctx, scheme := context.Background(), testScheme(t)
			cr := instance()
			configure(cr)
			database := &corev1.Secret{ObjectMeta: metav1.ObjectMeta{Name: "db", Namespace: cr.Namespace}}
			denied := errors.New("forbidden")
			cli := fake.NewClientBuilder().WithScheme(scheme).WithStatusSubresource(cr).WithObjects(cr, database).WithInterceptorFuncs(interceptor.Funcs{
				Get: func(ctx context.Context, cli client.WithWatch, key client.ObjectKey, obj client.Object, options ...client.GetOption) error {
					if key.Name == "db-ca" || key.Name == "oauth-ca" || key.Name == cr.Name+suffixDBCA {
						return denied
					}
					return cli.Get(ctx, key, obj, options...)
				},
			}).Build()
			r := &TadossReconciler{Client: cli, Scheme: scheme}
			if _, _, err := r.reconcileCredentials(ctx, cr, database); !errors.Is(err, denied) {
				t.Fatalf("a CA read error must be returned, got %v", err)
			}
		})
	}
}

func TestPEMCertificates(t *testing.T) {
	cert := testCertificatePEM(t)
	key := string(pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: []byte("key")}))
	for name, test := range map[string]struct {
		data string
		want bool
	}{
		"certificate":       {cert, true},
		"bundle":            {cert + cert, true},
		"empty":             {"", false},
		"not PEM":           {"not a certificate", false},
		"private key":       {key, false},
		"certificate + key": {cert + key, false},
		"corrupt block":     {string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: []byte("junk")})), false},
	} {
		if got := pemCertificates(test.data); got != test.want {
			t.Errorf("%s: pemCertificates = %v, want %v", name, got, test.want)
		}
	}
}

func testCertificatePEM(t *testing.T) string {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	serial, err := rand.Int(rand.Reader, big.NewInt(1<<62))
	if err != nil {
		t.Fatal(err)
	}
	template := &x509.Certificate{SerialNumber: serial, Subject: pkix.Name{CommonName: "test CA"}, NotBefore: time.Now(), NotAfter: time.Now().Add(time.Hour), IsCA: true, BasicConstraintsValid: true}
	der, err := x509.CreateCertificate(rand.Reader, template, template, &key.PublicKey, key)
	if err != nil {
		t.Fatal(err)
	}
	return string(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der}))
}

func TestRequiredSecretReferenceWinsOverOptionalReference(t *testing.T) {
	for _, requiredSource := range []string{"envFrom", "volume", "auth"} {
		t.Run(requiredSource, func(t *testing.T) {
			ctx, scheme := context.Background(), testScheme(t)
			cr := instance()
			cr.Spec.Backends.DB.ProvidedBy = tadossv1.ProviderExternal
			cr.Spec.Auth.TokenSecret = "token"
			cr.Spec.API.EnvFrom = []corev1.EnvFromSource{{SecretRef: &corev1.SecretEnvSource{LocalObjectReference: corev1.LocalObjectReference{Name: "settings"}, Optional: ptr.To(requiredSource != "envFrom")}}}
			cr.Spec.Worker.Volumes = []corev1.Volume{{Name: "settings", VolumeSource: corev1.VolumeSource{Secret: &corev1.SecretVolumeSource{SecretName: "settings", Optional: ptr.To(requiredSource != "volume")}}}}
			if requiredSource == "auth" {
				cr.Spec.Auth.BasicSecret = "settings"
			}
			database := &corev1.Secret{ObjectMeta: metav1.ObjectMeta{Name: "db", Namespace: cr.Namespace}}
			token := &corev1.Secret{ObjectMeta: metav1.ObjectMeta{Name: "token", Namespace: cr.Namespace}, Data: map[string][]byte{"token": []byte("test-token")}}
			r := &TadossReconciler{Client: fake.NewClientBuilder().WithScheme(scheme).WithStatusSubresource(cr).WithObjects(cr, token).Build(), Scheme: scheme}
			credentials, result, err := r.reconcileCredentials(ctx, cr, database)
			if err != nil || credentials != nil || result.RequeueAfter == 0 {
				t.Fatalf("missing required Secret must block reconciliation: credentials=%v, result=%v, err=%v", credentials != nil, result, err)
			}
		})
	}
}
