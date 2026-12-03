package defaults

import (
	"os"
	"path/filepath"
	"testing"

	tadossv1 "github.com/livewyer-ops/tadoss/operator/api/v1alpha1"
	corev1 "k8s.io/api/core/v1"
	"k8s.io/apimachinery/pkg/api/resource"
	metav1 "k8s.io/apimachinery/pkg/apis/meta/v1"
)

func TestResolvePrecedenceAndValidation(t *testing.T) {
	installation := Installation{Profile: "single-server", BaseDomain: "example.com", IngressClassName: "traefik", Revision: "revision"}
	source := &tadossv1.Tadoss{ObjectMeta: metav1.ObjectMeta{Name: "data", Namespace: "team"}, Spec: tadossv1.TadossSpec{Version: "0.1.0-rc1"}}
	resolved := source.DeepCopy()
	if err := Resolve(resolved, installation); err != nil {
		t.Fatal(err)
	}
	if source.Spec.Profile != "" || resolved.Spec.Profile != "single-server" || resolved.Spec.Ingress.Host != "api.data.team.example.com" || resolved.Status.Resolved.DefaultsRevision != "revision" {
		t.Fatal("defaults must resolve on the working copy")
	}
	resolved.Spec.Profile = "multi-server"
	resolved.Spec.API.Image = "example.com/api@sha256:abcdef"
	if err := Resolve(resolved, installation); err != nil || resolved.Spec.Profile != "multi-server" || resolved.Spec.API.Image != "example.com/api@sha256:abcdef" {
		t.Fatal("explicit values must win", err)
	}
	for _, version := range []string{"", "latest", "0.2.0"} {
		resolved.Spec.Version = version
		if Resolve(resolved, installation) == nil {
			t.Fatal("unsupported version accepted")
		}
	}
	resolved.Spec.Version = "0.1.0-rc1"
	resolved.Spec.API.Resources = corev1.ResourceRequirements{Requests: corev1.ResourceList{corev1.ResourceMemory: resource.MustParse("1Gi")}, Limits: corev1.ResourceList{corev1.ResourceMemory: resource.MustParse("64Mi")}}
	if Resolve(resolved, installation) == nil {
		t.Fatal("invalid explicit resources accepted")
	}
}

func TestResolveRejectsUnusableCAReferences(t *testing.T) {
	oauth := tadossv1.OAuth2Spec{Issuer: "https://issuer.example", Audience: "tadoss", JWKSURI: "https://issuer.example/jwks"}
	selector := func(name, key string, optional *bool) *corev1.ConfigMapKeySelector {
		return &corev1.ConfigMapKeySelector{LocalObjectReference: corev1.LocalObjectReference{Name: name}, Key: key, Optional: optional}
	}
	optional := true
	for name, change := range map[string]func(*tadossv1.Tadoss){
		"OAuth2 CA without name":   func(cr *tadossv1.Tadoss) { cr.Spec.Auth.OAuth2.CAConfigMap = selector("", "ca.crt", nil) },
		"OAuth2 CA without key":    func(cr *tadossv1.Tadoss) { cr.Spec.Auth.OAuth2.CAConfigMap = selector("ca", "", nil) },
		"optional OAuth2 CA":       func(cr *tadossv1.Tadoss) { cr.Spec.Auth.OAuth2.CAConfigMap = selector("ca", "ca.crt", &optional) },
		"database CA without name": func(cr *tadossv1.Tadoss) { cr.Spec.Backends.DB.External.CAConfigMap = selector("", "ca.crt", nil) },
		"optional database CA": func(cr *tadossv1.Tadoss) {
			cr.Spec.Backends.DB.External.CAConfigMap = selector("ca", "ca.crt", &optional)
		},
		"API volume named oauth2-ca":      func(cr *tadossv1.Tadoss) { cr.Spec.API.Volumes = []corev1.Volume{{Name: "oauth2-ca"}} },
		"worker volume named database-ca": func(cr *tadossv1.Tadoss) { cr.Spec.Worker.Volumes = []corev1.Volume{{Name: "database-ca"}} },
		"mount on the OAuth2 CA path": func(cr *tadossv1.Tadoss) {
			cr.Spec.API.VolumeMounts = []corev1.VolumeMount{{Name: "own", MountPath: "/etc/tadoss/oauth2-ca/"}}
		},
		"mount on an uncleaned database CA path": func(cr *tadossv1.Tadoss) {
			cr.Spec.Worker.VolumeMounts = []corev1.VolumeMount{{Name: "own", MountPath: "/etc/tadoss//database-ca/."}}
		},
		"mount inside the OAuth2 CA path": func(cr *tadossv1.Tadoss) {
			cr.Spec.API.VolumeMounts = []corev1.VolumeMount{{Name: "own", MountPath: "/etc/tadoss/oauth2-ca/extra"}}
		},
	} {
		cr := &tadossv1.Tadoss{Spec: tadossv1.TadossSpec{Version: "0.1.0-rc1", Profile: "single-server", Auth: tadossv1.AuthSpec{OAuth2: oauth}}}
		change(cr)
		if Resolve(cr, Installation{}) == nil {
			t.Errorf("%s accepted", name)
		}
	}
	cr := &tadossv1.Tadoss{Spec: tadossv1.TadossSpec{Version: "0.1.0-rc1", Profile: "single-server", Auth: tadossv1.AuthSpec{OAuth2: oauth}}}
	cr.Spec.Auth.OAuth2.CAConfigMap = selector("ca", "ca.crt", ptrFalse())
	cr.Spec.API.Volumes = []corev1.Volume{{Name: "own-ca"}}
	cr.Spec.API.VolumeMounts = []corev1.VolumeMount{{Name: "own-ca", MountPath: "/etc/tadoss/own-ca"}}
	if err := Resolve(cr, Installation{}); err != nil {
		t.Fatal(err)
	}
}

func ptrFalse() *bool {
	value := false
	return &value
}

func TestInstallationRejectsUnknownSettings(t *testing.T) {
	path := filepath.Join(t.TempDir(), "defaults.yaml")
	for _, content := range []string{"profile: unknown\n", "baseDomain: bad..domain\n", "profile: single-server\nunknown: value\n"} {
		if err := os.WriteFile(path, []byte(content), 0600); err != nil {
			t.Fatal(err)
		}
		if Load(path).Error == "" {
			t.Fatal("invalid installation accepted")
		}
	}
}

func TestResolveRejectsMalformedOAuthAndIngressClass(t *testing.T) {
	for _, oauth := range []tadossv1.OAuth2Spec{
		{Issuer: "https://issuer.example"},
		{Issuer: "https://", Audience: "tadoss", JWKSURI: "https://issuer.example/jwks"},
		{Issuer: "https://user:password@issuer.example", Audience: "tadoss", JWKSURI: "https://issuer.example/jwks"},
		{Issuer: "https://issuer.example", Audience: "tadoss", JWKSURI: "http://issuer.example/jwks"},
		{Algorithms: []string{"HS256"}},
		{CAConfigMap: &corev1.ConfigMapKeySelector{LocalObjectReference: corev1.LocalObjectReference{Name: "oauth-ca"}, Key: "ca.crt"}},
	} {
		cr := &tadossv1.Tadoss{Spec: tadossv1.TadossSpec{Version: "0.1.0-rc1", Profile: "single-server", Auth: tadossv1.AuthSpec{OAuth2: oauth}}}
		if Resolve(cr, Installation{}) == nil {
			t.Fatal("invalid OAuth accepted")
		}
	}
	cr := &tadossv1.Tadoss{Spec: tadossv1.TadossSpec{Version: "0.1.0-rc1", Profile: "single-server"}}
	if Resolve(cr, Installation{IngressClassName: "INVALID_CLASS"}) == nil {
		t.Fatal("invalid installation ingress class accepted")
	}
	cr.Spec.Ingress.ClassName = "traefik"
	cr.Spec.Auth.OAuth2 = tadossv1.OAuth2Spec{Issuer: "https://issuer.example", Audience: "tadoss", JWKSURI: "https://issuer.example/jwks", Algorithms: []string{"RS256", "EdDSA"}}
	if err := Resolve(cr, Installation{}); err != nil {
		t.Fatal(err)
	}
}
