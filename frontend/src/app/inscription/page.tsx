import { SignupForm } from "@/components/auth-forms";
import { Card } from "@/components/ui";

export const metadata = { title: "Créer un compte" };

export default function SignupPage() {
  return (
    <div className="mx-auto max-w-md">
      <h1 className="mb-1 text-2xl font-semibold tracking-tight text-slate-900">Créer un compte</h1>
      <p className="mb-4 text-sm text-slate-600">
        Un compte par entreprise. Vous compléterez ensuite votre profil : il sert à vous recommander des appels d&apos;offres.
      </p>
      <Card>
        <SignupForm />
      </Card>
    </div>
  );
}
